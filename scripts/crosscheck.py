"""Alternate-source review. URL discovery is never verification.

Currently supports exact-subject MLS advertisements on Redfin and Coldwell
Banker Homes. The two sites may syndicate the same MLS feed; agreement is
corroboration of the advertisement, not independent title verification.
"""
import datetime as dt
import re
from urllib.parse import urlsplit
from catalog import keys
from discover import cutoff, today
from reach_discovery import clean_url

HOSTS={"www.redfin.com":"redfin","redfin.com":"redfin",
       "www.coldwellbankerhomes.com":"coldwell","coldwellbankerhomes.com":"coldwell",
       "www.coldwellbanker.com":"coldwell","coldwellbanker.com":"coldwell"}

def family(url):
    return HOSTS.get(urlsplit(url or "").hostname)

def supported(url):
    safe=clean_url(url)
    if not safe:return None
    path=urlsplit(safe).path
    if family(safe)=="redfin" and re.search(r"/home/\d+/?$",path):return safe
    if family(safe)=="coldwell" and re.search(r"/(?:pid_\d+|lid-[\w-]+)/?$",path):return safe
    return None

def norm(s):
    return re.sub(r"[^a-z0-9]","",str(s or "").lower())

def take_date(text):
    for fmt in ("%b %d, %Y","%B %d, %Y","%m/%d/%Y","%Y-%m-%d"):
        try:return dt.datetime.strptime(text.strip(),fmt).date()
        except ValueError:pass
    return None

DATE=r"(?:[A-Za-z]{3,9} \d{1,2}, \d{4}|\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2})"
MONEY=r"\$\s*([\d,]+)(?![\d,.])"
NEGATIVE=r"(?im)^\s*(?:Pending|Sale Pending|Contingent|Under Contract|Sold|Off Market|Withdrawn|Not For Sale)\s*$"
EXCEPTIONS=r"\b(?:leasehold|land lease|ground lease|lease only|for lease|business only|opening bid|auction|fractional ownership|timeshare|share of ownership|co-op|cooperative|viager|ejido|communal|Rancho Sequoia|Murder Mountain)\b"
UNUSUAL=r"\b(?:former|converted|historic|old)\s+(?:school(?:house)?|church|chapel|grange(?: hall)?|fire station|post office|barn|camp|motel|mill|resort|nursery)|\bearly-\d{4}s? barn\b|\bghost town\b|\briverfront\b|\bcreek frontage\b|\bwaterfront\b|\bprivate island\b|\bcreek (?:on|through|meandering through)\b"

def get_address(evidence,node):
    from review import nodes, same_subject
    entity=node.get("mainEntity") or node.get("about") or node
    choices=[entity.get("address",{})] if isinstance(entity,dict) else []
    if not any(isinstance(x,dict) and x.get("streetAddress") for x in choices):
        choices.extend(n.get("address",{}) for n in nodes(evidence.get("structured",[]))
                       if same_subject(n.get("url"),evidence["url"]))
    addresses=[x for x in choices if isinstance(x,dict) and all(x.get(k) for k in ("streetAddress","addressLocality","addressRegion","postalCode"))]
    if not addresses:raise ValueError("exact address missing")
    if len({tuple(norm(x.get(k)) for k in ("streetAddress","addressLocality","addressRegion","postalCode")) for x in addresses})!=1:
        raise ValueError("conflicting address")
    a=addresses[0]
    if not re.fullmatch(r"[A-Z]{2}",str(a["addressRegion"])) or not re.fullmatch(r"\d{5}(?:-\d{4})?",str(a["postalCode"])):
        raise ValueError("unsupported US address")
    return a

def source_offer(evidence):
    from review import primary_offer, nodes, same_subject, types
    try:return primary_offer(evidence)
    except ValueError:
        # Coldwell's national site omits the Product URL but the exact offer
        # URL and a separately bound structured address are present.
        if family(evidence["url"])!="coldwell":raise
        choices=[]
        for n in nodes(evidence.get("structured",[])):
            offer=n.get("offers")
            if not isinstance(offer,dict) or not types(n)&{"Product","RealEstateListing"}:continue
            if n.get("url") and not same_subject(n["url"],evidence["url"]):continue
            if not same_subject(offer.get("url"),evidence["url"]):continue
            try:p=float(offer["price"])
            except (ValueError,TypeError,KeyError):continue
            if 0<p<100000000:choices.append((n,offer,p))
        if len(choices)!=1:raise ValueError("ambiguous exact offer")
        return choices[0]

def original_history(text,source,mls):
    """Only dated MLS listing events, never the crawl/added/updated field."""
    if source=="redfin":
        section=re.search(r"(?is)\nSale and tax history for[^\n]*\n.*?\n(?:MLS[A-Z0-9]*|NWMLS|RMLS|SOMLS)\s*#?\s*"+re.escape(mls)+r"\s*\n(.*?)(?=\n(?:MLS[A-Z0-9]*|NWMLS|RMLS|SOMLS)\s*#|\nPublic Records|\nYear\n|\nPublic record|\Z)",text)
        if not section:return None
        found=re.findall(r"(?im)^("+DATE+r")\s*\nListed\s*\n"+MONEY,section.group(1))
    else:
        section=re.search(r"(?is)\nPrice & Sales History for[^\n]*\n(.*?)(?=\nDisclaimer:|\nEstimate the Cost|\Z)",text)
        if not section:return None
        found=re.findall(r"(?im)^("+DATE+r")\s*\nListed\s*\n"+MONEY+r"\s*\n[^\n]*\nMLS\s*$",section.group(1))
    dates={take_date(value) for value,_ in found}
    return next(iter(dates)) if len(dates)==1 and None not in dates else None

def gallery(node,mls):
    items=[]
    for obj in (node,node.get("mainEntity") or {}):
        if not isinstance(obj,dict):continue
        images=obj.get("image",[])
        for im in images if isinstance(images,list) else [images]:
            u=im.get("url") if isinstance(im,dict) else im
            if not isinstance(u,str):continue
            p=urlsplit(u)
            photo_host=p.hostname or ""
            if p.scheme=="https" and photo_host in {"ssl.cdn-redfin.com","m.cbhomes.com","m1.cbhomes.com","images-listings.coldwellbanker.com"} and re.search(r"(?<!\d)"+re.escape(mls)+r"(?!\d)",p.path):
                items.append(u)
    return list(dict.fromkeys(items))

def facts(evidence):
    from review import same_subject
    url=evidence["url"]; src=family(url)
    if not supported(url) or not evidence.get("status","").startswith("opened") or not same_subject(evidence.get("final"),url):
        raise ValueError("alternate source not accessible or redirected")
    if evidence.get("canonical") and not same_subject(evidence["canonical"],url):raise ValueError("canonical subject differs")
    node,offer,p=source_offer(evidence)
    if offer.get("priceCurrency")!="USD" or offer.get("availability","").rsplit("/",1)[-1]!="InStock":
        raise ValueError("alternate source does not advertise active USD sale")
    text=evidence.get("text","")
    if src=="redfin":
        # Redfin places related properties AFTER its subject's description.
        cut=text.split("\nAbout this home",1)
        if len(cut)!=2:raise ValueError("missing Redfin primary listing section")
        header=cut[0].split("\nStreet View")[-1][-1800:]
        matches=re.findall(r"(?im)^\s*•?Source:[^\n#]*#\s*(\d{5,15})\s*$",cut[1].split("\nPayment calculator",1)[0])
        # The title independently identifies the MLS when available.
        title=text.splitlines()[0]
        matches+=re.findall(r"(?i)\bMLS\s*#\s*(\d{5,15})\b",title)
        lot=re.findall(r"(?im)^(\d+(?:\.\d+)?)\s*\nacres \(lot\)\s*$",header)
        land=bool(re.search(r"(?im)^Land\s*$",header))
        main=text.split("\nNearby comparable homes",1)[0]
        parcels=re.findall(r"(?im)^APN\s*\n([A-Za-z0-9-]{5,30})\s*$",main)
    else:
        cut=re.split(r"\n(?:Property Description|About This (?:Land|Home))",text,maxsplit=1,flags=re.I)
        if len(cut)!=2:raise ValueError("missing Coldwell primary listing section")
        header=cut[0][-3000:]
        matches=re.findall(r"(?i)\bMLS\s*#?\s*:?\s*(\d{5,15})\b",text.splitlines()[0])
        matches+=re.findall(r"(?im)^MLS\s*#\s*\n(\d{5,15})\s*$",header)
        main=text.split("\nPrice & Sales History",1)[0]
        # Lot area is explicitly a land area, not building square footage.
        lot=re.findall(r"(?im)^Lot Size \(Acres\):\s*(\d+(?:\.\d+)?)\s*$",main)
        if not lot:lot=re.findall(r"(?im)^(\d+(?:\.\d+)?)\s*\nAcres \(Lot\)\s*$",header)
        land=bool(re.search(r"(?im)^\s*(?:Land|Residential Lots|Vacant Land)\s*$",header))
        parcels=re.findall(r"(?im)^APN:\s*([A-Za-z0-9-]{5,30})\s*$",main)
    if re.search(NEGATIVE,header):raise ValueError("conflicting or non-active primary status")
    if not re.search(r"(?im)^\s*(?:Active|For sale)\s*$",header):raise ValueError("active primary status missing")
    prices={float(v.replace(",","")) for v in re.findall(r"(?m)^\s*"+MONEY+r"(?:\s*[-–][^\n]*)?\s*$",header)}
    if prices!={p}:raise ValueError("primary asking price disagrees")
    if len(set(matches))!=1:raise ValueError("MLS identity missing or conflicting")
    mls=matches[0]
    a=get_address(evidence,node)
    street=norm(a["streetAddress"])
    if not street or street not in norm(header):raise ValueError("primary address differs")
    description=node.get("description") or ""
    if re.search(EXCEPTIONS,description,re.I):raise ValueError("nonstandard ownership or auction")
    acres=float(lot[0]) if lot and len(set(lot))==1 else None
    parcel=parcels[0] if parcels and len(set(parcels))==1 else None
    return dict(url=url,family=src,price=p,mls=mls,address=a,
                acres=acres,parcel=parcel,land=land,description=description,
                date=original_history(text,src,mls),images=gallery(node,mls),sha256=evidence["sha256"])

def address_key(f):
    a=f["address"]
    return tuple(norm(a[k]) for k in ("streetAddress","addressLocality","addressRegion","postalCode"))

def matches_existing(f,row):
    # Legacy rows may have no street address. A matched stored MLS plus state
    # is safe; otherwise require a precise full street + locality match.
    if f["address"]["addressRegion"]!=row.get("state"):return False
    if row.get("mls"):return str(row["mls"])==f["mls"]
    location=row.get("location","").split(",")
    street=row.get("address") or location[0]
    return len(location)>1 and norm(street)==norm(f["address"]["streetAddress"]) and norm(location[1])==norm(f["address"]["addressLocality"])

def decide(primary,catalog,archive,photo_check):
    """Fallback changes require two distinct source families agreeing."""
    from collect import url_key
    pages=[primary]+primary.get("alternateEvidence",[])
    verified=[]
    for page in pages:
        try:verified.append(facts(page))
        except (ValueError,TypeError,KeyError,AttributeError):continue
    existing=next((r for r in catalog if url_key(r["url"])==url_key(primary["url"])),None)
    if existing:
        verified=[f for f in verified if matches_existing(f,existing)]
    else:
        # An inaccessible originating page cannot establish identity. Search
        # results can locate independent advertisements, but do not override it.
        anchor=next((f for f in verified if url_key(f["url"])==url_key(primary["url"])),None)
        if anchor is None:raise ValueError("original candidate identity unavailable; independent lead needs review")
        verified=[f for f in verified if f["mls"]==anchor["mls"] and address_key(f)==address_key(anchor)]
    if len({f["family"] for f in verified})<2:raise ValueError("two corroborating listing source families unavailable")
    if len({(f["mls"],address_key(f),f["price"]) for f in verified})!=1:
        raise ValueError("alternate listing sources disagree on identity or price")
    # Multiple URLs from a single brokerage are not two sources. Prefer its
    # most complete primary page, while retaining disagreement checks above.
    selected={}
    for f in verified:
        score=sum(bool(f[k]) for k in ("date","parcel","acres","images"))
        if f["family"] not in selected or score>sum(bool(selected[f["family"]][k]) for k in ("date","parcel","acres","images")):
            selected[f["family"]]=f
    one=next(iter(selected.values())); price=one["price"]
    if not 0<price<=250000:raise ValueError("asking price exceeds budget")
    # Veto a conflicting visible inactive primary advertisement for a known
    # subject instead of interpreting it as stale or silently ignoring it.
    if primary.get("status","").startswith("opened"):
        top=primary.get("text","").split("\nAbout this home",1)[0].split("\nProperty Description",1)[0][:6000]
        if re.search(NEGATIVE,top):raise ValueError("primary source reports a conflicting status")
    # A matching MLS in a non-active alternative's title is an explicit veto.
    for page in pages:
        if not page.get("status","").startswith("opened"):continue
        title=page.get("text","").splitlines()[:1]
        if not title or not re.search(r"(?<!\d)"+re.escape(one["mls"])+r"(?!\d)",title[0]):continue
        top=re.split(r"\n(?:About this home|Property Description|About This Land)",page.get("text",""),maxsplit=1,flags=re.I)[0][-3500:]
        if re.search(NEGATIVE,top):raise ValueError("matched alternate reports conflicting status")
    observation=dict(source=one["url"],status="active",identityChecked=True,
                     reviewEngine="cross-source-v1",evidence=[{"url":f["url"],"sha256":f["sha256"]} for f in verified])
    if existing:
        if price==existing["price"]:return None
        return dict(observation,id=existing["id"],previousPrice=existing["price"],currentPrice=price)
    verified=list(selected.values())
    # First release supports new US PNW land parcels only. Other types and
    # foreign currency remain in original verifier or manual review.
    a=one["address"]; state=a["addressRegion"]
    if state not in {"OR","WA"} or not all(f["land"] for f in verified):raise ValueError("new alternate-source property type or geography needs review")
    if not all(f["date"] for f in verified) or len({f["date"] for f in verified})!=1:
        raise ValueError("original listing history missing or conflicting")
    date=one["date"]
    if not cutoff(today())<=date<=today():raise ValueError("original listing date outside four-calendar-month window")
    if not all(f["acres"] and f["acres"]>0 for f in verified) or max(f["acres"] for f in verified)-min(f["acres"] for f in verified)>.01:
        raise ValueError("land area not corroborated")
    # Positive evidence of an advertised sale of the physical parcel: two
    # land-for-sale offers tied to the same parcel ID and MLS. This verifies
    # advertised sale, NOT a title deed or an independently verified fee simple.
    if not all(f["parcel"] for f in verified) or len({norm(f["parcel"]) for f in verified})!=1:
        raise ValueError("physical parcel ownership offer not corroborated")
    if not all(re.search(UNUSUAL,f["description"],re.I) for f in verified):
        raise ValueError("distinctive suitability not corroborated")
    # No raw description is republished. Conservative generic facts are
    # deliberate; details, swimming and title are not automatically asserted.
    street=a["streetAddress"]; city=a["addressLocality"]
    location=f"{street}, {city}, {state} {a['postalCode']}"
    identifier=f"{state.lower()}-mls-{one['mls']}"
    record=dict(id=identifier,name=f"Distinctive land in {city}",location=location,address=street,state=state,
                mls=one["mls"],parcel=one["parcel"],price=price,acres=one["acres"],url=one["url"],
                water="Confirm water access, seasonal flow and swimming suitability.",waterfront=False,waterType="unknown",
                buildings="Land listing; verify included structures and permitted use.",
                utilities="Utilities and building approvals require individual verification.",
                why="Two matching property advertisements describe distinctive land.",
                risks="Advertised sale of the identified parcel, not independent title verification. Verify legal ownership, access, condition, zoning, flood and fire risk.",
                categories=["getaway"],features=["oddity"],score=7.5,source="MLS listing, corroborated across two source families")
    if set().union(*(keys(r) for r in [*catalog,*archive])) & keys(record):raise ValueError("catalog/archive duplicate")
    for page in verified:
        for image in page["images"][:3]:
            try:checked=photo_check(dict(kind="photo",url=image))
            except Exception:continue
            if checked.get("status")=="decoded" and min(checked.get("pixels",[0]))>=200 and checked.get("photoType")=="photograph":
                record["image"]=image
                return dict(observation,id=identifier,record=record,originalListed=str(date),photoChecked=True)
    raise ValueError("source-bound property photographs failed verification")
