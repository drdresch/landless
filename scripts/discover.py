"""Daily source, listing and photo checks. Run again to resume a dated checkpoint."""
import argparse
import concurrent.futures
import datetime as dt
import hashlib
import json
import os
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / "research" / "pipeline"
REGIONS = {"OR": "Oregon", "WA": "Washington", "CA": "Northern California",
           "West": "New Mexico Nevada Colorado Arizona", "US": "Other eligible U.S. areas",
           "PR": "Puerto Rico", "MX": "México", "ES": "España", "FR": "France"}

MAINE_SOURCES = {
    "realtyofmaine.com", "acres-away.com", "meservier.com", "maryroyportland.com",
    "crownlakesrealty.com", "merealestateco.com", "mainehomesearcher.com",
    "discovermainehomes.com", "sargentre.com", "mainelistings.com",
}


def is_maine_state(value):
    return str(value or "").strip().upper() in {"ME", "MAINE"}


CARIBBEAN_EXCLUDED = {"SX", "VI", "VG", "BQ", "CW", "AW", "BS", "JM", "DO", "DM", "AG", "BB", "GD", "KN", "LC", "VC", "TT", "TC", "KY", "HT", "CU", "MF", "BL", "GP", "MQ"}
CARIBBEAN_SOURCES = {"kwsintmaarten.com", "myrealestatesxm.com", "realestatesxm.com", "4u-realestate.org", "coldwellbankervi.com", "seaglassproperties.com", "caribbeanlifeproperties.com", "seaglassvi.com", "stthomasusvirginislandsrealestate.com"}


def is_excluded_island_apartment(row):
    """Legacy helper name: exclude Caribbean jurisdictions other than Puerto Rico."""
    if any(str(row.get(k) or "").upper() in CARIBBEAN_EXCLUDED for k in ("state", "region")):
        return True
    parts = urllib.parse.urlsplit(row.get("url") or "")
    host = (parts.hostname or row.get("domain") or row.get("source") or "").lower()
    if any(host == domain or host.endswith("." + domain) for domain in CARIBBEAN_SOURCES):
        return True
    if str(row.get("state") or row.get("region") or "").upper() in {"PR", "MX"}:
        return False
    label = " ".join(str(row.get(k) or "") for k in ("title","name","location","address")) + " " + parts.path.replace("-", " ")
    return bool(re.search(r"\b(?:St\.?\s*Croix|Sint Maarten|St\.?\s*Maarten|Saint Martin|(?:U\.?S\.? |British )?Virgin Islands|USVI|St\.?\s*Thomas|St\.?\s*John|Cayman Islands|Bahamas|Turks and Caicos|Dominican Republic|Jamaica|Barbados|Aruba|Curaçao|Curacao|Bonaire|Haiti|Cuba|Antigua and Barbuda|Saint Lucia|Saint Kitts|Saint Vincent|Trinidad and Tobago|Grenada|Guadeloupe|Martinique|Montserrat|Anguilla)\b", label, re.I))


def is_maine_lead(row):
    if is_maine_state(row.get("state")) or is_maine_state(row.get("region")):
        return True
    url = row.get("url") or ""
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or row.get("domain") or "").lower()
    if any(host == domain or host.endswith("." + domain) for domain in MAINE_SOURCES):
        return True
    if row.get("region") in {"FR", "ES", "MX", "PR", "SX", "VI", "France", "Spain", "Mexico"}:
        return False
    if re.search(r"/(?:me|maine)/|[-_/]me[-_]0[34]\d{3}(?!\d)", parts.path, re.I):
        return True
    label = " ".join(row.get(key) or "" for key in ("title", "name", "location", "address"))
    return bool(re.search(r"\bMaine\b(?!-)|,\s*ME\s*(?:[,|•–—]|0[34]\d{3}|$)", label, re.I))


def read(path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(f.name, path)


def today():
    return dt.datetime.now(ZoneInfo("America/Los_Angeles")).date()


def cutoff(day):
    import calendar
    year, month = divmod(day.year * 12 + day.month - 5, 12)
    return day.replace(year=year, month=month + 1,
                       day=min(day.day, calendar.monthrange(year, month + 1)[1]))


def fetch(url, image=False):
    if urllib.parse.urlsplit(url).scheme not in {"https", "http"}:
        raise ValueError("missing or unsupported URL")
    headers = {"User-Agent": "LandlessResearch/2.0"}
    if image:
        headers["Referer"] = "https://landless.netlify.app/"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=12) as r:
        return r.geturl(), r.headers.get_content_type(), r.read(4000000)


def inspect(task, cache=None):
    url = task["url"]
    final, mime, body = fetch(url, task["kind"] == "photo")
    result = {"final": final, "mime": mime}
    if task["kind"] == "photo":
        from io import BytesIO
        from PIL import Image
        with Image.open(BytesIO(body)) as im:
            im.load()
            result["pixels"] = list(im.size)
        result["status"] = "decoded" if min(result["pixels"]) > 10 else "small image"
        return result
    if mime not in {"text/html", "application/xhtml+xml", "application/pdf"}:
        raise ValueError("unexpected response " + mime)
    if cache:
        cache.mkdir(parents=True, exist_ok=True)
        (cache / hashlib.sha256(url.encode()).hexdigest()).write_bytes(body)
    from html.parser import HTMLParser
    class Text(HTMLParser):
        def __init__(self):
            super().__init__()
            self.parts = []
            self.skip = False
        def handle_starttag(self, tag, attrs):
            if tag in ("script", "style"):
                self.skip = True
        def handle_endtag(self, tag):
            if tag in ("script", "style"):
                self.skip = False
        def handle_data(self, data):
            if not self.skip:
                self.parts.append(data)
    if mime == "application/pdf":
        return dict(result, status="PDF needs review")
    parser = Text()
    parser.feed(body.decode(errors="replace"))
    plain = " ".join(" ".join(parser.parts).split())
    if len(plain) < 180 or re.search(r"verify you are human|checking your browser|access denied|captcha challenge|enable javascript and cookies to continue|just a moment|unusual traffic", plain[:1000], re.I):
        raise ValueError("blocked or insufficient page content")
    result["status"] = "page opened; requires evidence review"
    pattern = r"(?:Originally listed|Listing date|Original list date|New listing|Listed for sale|Price reduced|Off market|Sale pending|Sold on|Property status)"
    result["evidenceHints"] = list(dict.fromkeys(m.group() for m in re.finditer(r".{0,40}"+pattern+r".{0,65}", plain, re.I)))[:12]
    return result


def run(args):
    from checkpoint import Checkpoints, restore_all
    from regions import discover
    if args.sync:
        restore_all(args.scope)
    journal=Checkpoints(args.scope,args.sync)
    last_flush=time.monotonic()
    def record(path,payload):
        nonlocal last_flush
        journal.add(path,payload)
        if time.monotonic()-last_flush>=60:
            journal.flush()
            last_flush=time.monotonic()
    day = today().isoformat()
    shard = "-".join(filter(None,[args.scope,args.region,args.category]))
    shard = re.sub(r"[^\w-]", "_", shard)
    path = PRIVATE / (day + "-" + shard + "-checks.json")
    state = read(path, {"date": day, "elapsedSeconds": 0, "checks": {}})
    checks = state["checks"]
    # Share today's successful network checks across shards. Retry failures once
    # per invocation; preserve outstanding work for a later source or next run.
    reusable={}
    for prev in PRIVATE.glob(day+"-"+args.scope+"*-checks.json"):
        for k,row in read(prev,{}).get("checks",{}).items():
            if row["status"]!="unverified":reusable[k]=row
    def tasks():
        if not args.region and not args.category:
            for row in read(ROOT / "listings.json"):
                for kind, field in [("listing","url"),("photo","image")]:
                    yield {"kind":kind,"id":row["id"],"url":row.get(field,"")}
        for watch in read(PRIVATE/"watchlist.json",[]):
            if not is_maine_lead(watch):
                yield {"kind":"watch","id":watch["id"],"url":watch["url"]}
        # Retry unresolved evidence across interruptions, including an opened page
        # with no reviewed disposition. A successful HTTP request is not a decision.
        reviewed = set()
        for report in PRIVATE.glob("*-decisions.json"):
            for row in read(report,[]):
                if row.get("final"):
                    reviewed.add(row["url"])
        priors = PRIVATE.glob("*-"+(shard if args.category or args.region else args.scope+"*")+"-checks.json")
        for prior in sorted(priors, reverse=True):
            for item in read(prior,{}).get("checks",{}).values():
                if item["kind"]=="discovery" and item["url"] not in reviewed and (not args.region or args.region==item.get("region")):
                    yield {k:item[k] for k in ("kind","url","region","title") if k in item}
        leads = read(args.leads) if args.leads else discover(args.scope,args.region,args.category,args.workers,record)
        for row in leads:
            if not (is_maine_lead(row) or is_excluded_island_apartment(row)):
                yield {"kind":"discovery","url":row["url"],"region":row.get("region"),"title":row.get("title","")}
    def work(t):
        for attempt in range(2):
            try:
                return dict(inspect(t, args.cache), attempts=attempt+1)
            except (ValueError, OSError, SyntaxError) as exc:
                error = str(exc)
                if isinstance(exc, urllib.error.HTTPError) and exc.code in (401,403,404,410):
                    break
                if attempt == 0:
                    time.sleep(1)
        return {"status": "unverified", "error": error, "attempts": attempt+1}
    start = time.monotonic()
    previous = state["elapsedSeconds"]
    seen = set()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        pending = {}
        def drain():
            finished,_ = concurrent.futures.wait(pending,return_when=concurrent.futures.FIRST_COMPLETED)
            changed={}
            for future in finished:
                k,t = pending.pop(future)
                try:
                    checks[k] = dict(t, **future.result())
                except Exception as exc:
                    checks[k] = dict(t,status="unverified",error=str(exc))
                changed[k]=checks[k]
            state["elapsedSeconds"] = previous + round(time.monotonic()-start,2)
            save(path,state)
            record(path,dict(state,checks=changed))
        for task in tasks():
            if is_maine_lead(task) or is_excluded_island_apartment(task):
                continue
            k = task["kind"] + ":" + (task["url"] or task.get("id",""))
            if k in seen or (k in checks and checks[k]["status"]!="unverified"):
                continue
            seen.add(k)
            if k in reusable:
                checks[k]=dict(reusable[k],**task)
                continue
            pending[pool.submit(work,task)] = (k,task)
            if len(pending)>=args.workers:
                drain()
        while pending:
            drain()
    save(path,state)
    journal.flush()
    register=PRIVATE/"sources.json"
    sources={r["domain"]:r for r in read(register,[])}
    for check in checks.values():
        if check["kind"]=="discovery" and not is_maine_lead(check) and check["status"].startswith("page opened") and re.search(r"realty|realtors?|immobilier|inmobiliaria|real estate group|property brokers",check.get("title",""),re.I):
            host=urllib.parse.urlsplit(check["final"]).hostname
            if host:
                domain=host.lower().removeprefix("www.")
                sources.setdefault(domain,{"domain":domain,"region":check.get("region") or "US","firstSeen":day})
    import fcntl
    with (PRIVATE/".sources.lock").open("w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        merged={r["domain"]:r for r in read(register,[])}
        merged.update(sources)
        save(register,list(merged.values()))
    if args.sync:
        journal.add(register,list(merged.values()))
        journal.flush()
    print(path, len(checks), "checks")
    if journal.errors:
        raise RuntimeError("private checkpoint push failed: "+"; ".join(journal.errors))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", choices=("all","resorts"), default="all")
    parser.add_argument("--sync",action="store_true",help="Push durable batches to private Git main")
    parser.add_argument("--region",choices=REGIONS)
    parser.add_argument("--category")
    parser.add_argument("--leads", type=Path)
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--workers", type=int, default=6)
    run(parser.parse_args())
