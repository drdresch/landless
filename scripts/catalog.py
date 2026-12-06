"""Apply evidence-reviewed observations to a current checkout. Publish outputs in one Git commit."""
import argparse
import datetime as dt
import math
import re
from urllib.parse import urlsplit, urlunsplit
from pathlib import Path
from discover import ROOT, cutoff, is_maine_state, read, save, today


def canonical(url):
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc.lower().removeprefix("www."),
                       parts.path.rstrip("/"), "&".join(p for p in parts.query.split("&")
                       if not p.startswith("utm_")), ""))


def keys(row):
    keys = {("id",row["id"]), ("url",canonical(row["url"]))}
    for field in ("parcel","mls"):
        if row.get(field):
            keys.add((field,row["state"],row[field].upper().strip()))
    if row.get("address"):
        address = re.sub(r"[^a-z0-9]+"," ",row["address"].casefold()).strip()
        keys.add(("address",row["state"],address))
    # Many legacy records put their street address in location.
    street=row["location"].split(",")[0]
    if re.match(r"^\d+\s+\w",street):
        keys.add(("street",row["state"],re.sub(r"[^a-z0-9]+"," ",street.casefold()).strip(),row["location"].split(",")[1].strip().casefold() if "," in row["location"] else ""))
    keys.add(("location-name",row["state"],re.sub(r"\W","",row["location"]+row["name"]).lower()))
    return keys


def apply(catalog, archive, observations, day):
    public = {r["id"]:dict(r,priceHistory=list(r["priceHistory"])) if "priceHistory" in r else dict(r) for r in catalog}
    if len(public) != len(catalog):
        raise ValueError("duplicate catalog ID")
    archived = list(archive)
    occupied = set().union(*(keys(r) for r in [*catalog,*archive]))
    result = {"added":[],"expired":[],"unavailable":[],"prices":[],"duplicates":[]}
    for obs in observations:
        if not obs.get("source","").startswith("https://") or not obs.get("evidence"):
            raise ValueError("missing source evidence")
        identifier = obs["id"]
        if obs.get("record") and identifier not in public:
            r = dict(obs["record"])
            if is_maine_state(r["state"]):
                raise ValueError("Maine is outside the listing area")
            if identifier != r["id"] or obs.get("status") != "active" or not obs.get("identityChecked"):
                raise ValueError("new property needs verified identity and status")
            if not obs.get("photoChecked") or not r["image"].startswith("https://"):
                raise ValueError("missing verified listing photo")
            has_size = math.isfinite(r["acres"]) and r["acres"] > 0
            if not (has_size and 0<r["price"]<=250000 and r["state"] not in ("MT","ID")
                    and r["url"].startswith("https://") and r.get("categories") and isinstance(r.get("features"),list)):
                raise ValueError("invalid property")
            if r["state"] in ("MX","ES","PR","FR","SX","VI") and not obs.get("residentialVerified"):
                raise ValueError("existing dwelling required")
            if r["state"] in ("ES","FR") and not (r.get("originalCurrency")=="EUR" and r.get("originalPrice") and obs.get("fxSource") and obs.get("fxDate")):
                raise ValueError("missing euro conversion evidence")
            if r["state"]=="MX" and not obs.get("advertisedUSD"):
                raise ValueError("Mexican asking price must be advertised in USD")
            if r["state"]=="SX" and not obs.get("advertisedUSD"):
                raise ValueError("Sint Maarten asking price must be advertised in USD")
            if r["state"] == "SX" and r.get("propertyType") not in ("house", "cottage", "townhouse"):
                raise ValueError("Sint Maarten listings must be houses, cottages or separately deeded townhouses")
            if r["state"] == "VI":
                if r.get("island") != "St. Croix" or r.get("propertyType") not in ("house", "cottage", "townhouse"):
                    raise ValueError("Only St. Croix houses, cottages and separately deeded townhouses qualify")
                if r["price"] >= 250000 or not obs.get("advertisedUSD"):
                    raise ValueError("St. Croix asking prices must be below $250,000 USD")
            original = dt.date.fromisoformat(obs["originalListed"])
            # A specifically requested St. Croix house can remain while advertised
            # active. Only a reviewed observation can grant this age exception.
            keep_while_available = r["state"] == "VI" and obs.get("keepWhileAvailable") is True
            r.pop("keepWhileAvailable", None)
            if keep_while_available:
                r["keepWhileAvailable"] = True
            if (original < cutoff(day) and not keep_while_available) or original > day or occupied & keys(r):
                result["duplicates" if occupied & keys(r) else "expired"].append(identifier)
                continue
            public[identifier] = dict(r,added=day.isoformat(),updated=day.isoformat())
            occupied.update(keys(r))
            result["added"].append(identifier)
        if identifier not in public:
            continue
        row = public[identifier]
        if obs.get("originalListed"):
            original = dt.date.fromisoformat(obs["originalListed"])
            if original > day:
                raise ValueError("future original date")
            if not row.get("originalListed") or row["originalListed"] >= original.isoformat():
                row.update(originalListed=original.isoformat(),originalDateSource=obs["source"])
        image = obs.get("image")
        if image and row.get("image") != image:
            if not (obs.get("photoChecked") and obs.get("identityChecked") and image.startswith("https://")):
                raise ValueError("unverified replacement photo")
            if row.get("image") != obs.get("previousImage"):
                raise ValueError("concurrent photo change")
            row["image"] = image
            result.setdefault("photos", []).append(identifier)
        if obs.get("status") in ("sold","withdrawn","pending-no-offers"):
            archived.append(dict(row, archived=day.isoformat(), removalReason=obs["status"],statusSource=obs["source"]))
            del public[identifier]
            result["unavailable"].append(identifier)
        elif "currentPrice" in obs and obs.get("status")=="active" and row["price"]!=obs["currentPrice"]:
            if not 0 < obs["currentPrice"] <= 250000:
                raise ValueError("price outside public budget; review for private watchlist")
            if row["state"] == "VI" and obs["currentPrice"] == 250000:
                raise ValueError("St. Croix asking prices must be below $250,000 USD")
            if row["price"] != obs["previousPrice"]:
                raise ValueError("concurrent price change")
            row.setdefault("priceHistory",[]).append({"from":row["price"],"to":obs["currentPrice"],"date":day.isoformat(),"source":obs["source"]})
            row.update(price=obs["currentPrice"],updated=day.isoformat())
            result["prices"].append(identifier)
    for identifier,row in list(public.items()):
        if (row.get("originalDateSource") and row.get("originalListed", "9999") < cutoff(day).isoformat()
                and not (row["state"] == "VI" and row.get("keepWhileAvailable") is True)):
            archived.append(dict(row, archived=day.isoformat(), removalReason="Original listing exceeds four calendar months.",statusSource=row["originalDateSource"]))
            del public[identifier]
            result["expired"].append(identifier)
    return list(public.values()),archived,result


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("observations",type=Path)
    args=p.parse_args()
    catalog,archive,result=apply(read(ROOT/"listings.json"),read(ROOT/"archived-listings.json",[]),read(args.observations),today())
    save(ROOT/"listings.json",catalog)
    save(ROOT/"archived-listings.json",archive)
    print(result)
