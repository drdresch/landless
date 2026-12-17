"""Anonymous, bounded Agent Reach supplement. Search hits are not evidence."""
import argparse
import datetime as dt
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from zoneinfo import ZoneInfo

VERSION = "1.6.2"
# Only known property-site URLs enter automated source review. Everything else
# (social posts, auction adverts, news, new broker domains) stays in the private receipt.
DIRECT_HOSTS = (
    "zillow.com", "redfin.com", "realtor.com", "landwatch.com", "landsearch.com",
    "land.com", "landflip.com", "crexi.com", "loopnet.com", "coldwellbanker.com",
    "coldwellbankerhomes.com", "unitedcountry.com", "circaoldhouses.com",
    "oldhousedreams.com", "movetobend.com", "frontstreetrealty.com", "legacyre.com",
    "realmo.com", "finditpr.com", "casalerta.com", "pincali.com", "idealista.com",
    "grupocountryhomes.com", "leggett-immo.com", "french-property.com",
    "trinitycountyproperties.com", "westcoastrealestateandappraisal.com",
    "brantleychristianson.com", "beachlooprealty.com", "cascadehasson.com",
    "oregonfirst.com", "greenhomesforsale.com",
)
DIRECT_PATH = re.compile(
    r"/(?:homedetails|realestateandhomes-detail|homes-for-sale|commercial-for-sale|"
    r"property-search/detail|listing|listings|property|properties|propiedad|"
    r"propriete|inmueble|inmuebles|annonce|detail-|land|home|homes)/?[^/]+|/lid-[^/]+|/pid_[0-9]+|/realestate/details/[0-9]+",
    re.I,
)
ODD = re.compile(
    r"church|chapel|grange|school|schoolhouse|former|ghost town|post office|"
    r"fire station|barn|motel|lodge|resort|campground|cabin|off.grid|riverfront|"
    r"creek frontage|waterfront|nursery|cannabis farm|greenhouse|mill|"
    r"iglesia|escuela|molino|finca|aldea|moulin|école|étang|camping",
    re.I,
)
AUCTION = re.compile(r"auction|foreclosure|surplus|tax sale|opening bid|subasta|enchères", re.I)

def day():
    return dt.datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()

def plan():
    # Search all existing regional groups, with two additional PNW lanes.
    return [
        ("OR","property",'Oregon "former church" OR "former school" OR "grange hall" real estate property for sale Oregon asking price under $250000'),
        ("WA","property",'Washington state "former church" OR "former school" OR "grange hall" real estate property for sale asking price under $250000'),
        ("PR","property","Puerto Rico finca casa río terreno con casa venta hasta 250000 dólares"),
        ("MX","property","México propiedad casa finca río costa venta hasta 250000 USD"),
        ("CA","property","Northern California closed campground former resort riverfront homesite cabin acreage for sale under $250000"),
        ("ES","property","España Galicia Asturias antiguo molino escuela casa rural finca en venta menos de 230000 euros"),
        ("West","property","New Mexico Colorado Nevada Arizona former campground old schoolhouse unusual acreage property for sale under $250000"),
        ("FR","property","France ancien moulin école maison rivière camping à vendre moins de 230000 euros"),
        ("US","property","old school church former campground waterfront homestead New York Vermont Great Lakes unusual real estate for sale under $250000"),
        ("OR","property","Oregon riverfront cabin acreage closed campground abandoned motel off grid property for sale asking price under $150000"),
        ("WA","property","Washington Olympic Peninsula riverside cabin acreage closed campground off grid real estate for sale asking price under $150000"),
        ("OR","auction","site:govdeals.com Oregon Washington real estate land parcel county surplus auction active lot asset"),
    ]

def clean_url(value):
    if not isinstance(value, str) or len(value) > 1200 or any(c.isspace() for c in value):
        return None
    try:
        p = urlsplit(value)
        host = (p.hostname or "").lower()
        if (p.scheme != "https" or not host or "." not in host or p.username or p.password
            or p.port not in (None,443) or not re.fullmatch(r"[a-z0-9.-]+",host)
            or not re.search(r"[a-z]{2,}$",host) or host.endswith((".local",".internal",".localhost"))):
            return None
        return urlunsplit(("https",host,p.path or "/","",""))
    except ValueError:
        return None

def allowed_host(host):
    return any(host == d or host.endswith("."+d) for d in DIRECT_HOSTS)

def make_lead(item, region, lane, query):
    if not isinstance(item,dict):
        return None
    url = clean_url(item.get("url"))
    if not url:
        return None
    title = re.sub(r"AIza[0-9A-Za-z_-]{30,}", "[redacted]", " ".join(str(item.get("title") or "").split()))[:240]
    text = str(item.get("text") or "")[:6000]
    host = urlsplit(url).hostname
    path = urlsplit(url).path
    combined = title + " " + text
    tags = sorted({m.group(0).lower() for m in ODD.finditer(combined)})[:12]
    # Search snippets may be stale; do not use a snippet as a price/status fact.
    # Retain hints only for triage. Look for real listing-sized paths and exclude
    # obvious categories, search pages and directories.
    direct = bool(lane == "property" and allowed_host(host) and DIRECT_PATH.search(path)
                  and not re.search(r"/(?:search|sold|rent|category)/?$",path,re.I)
                  and tags)
    if lane == "social" and not (host=="reddit.com" or host.endswith(".reddit.com") or
                                 host=="facebook.com" or host.endswith(".facebook.com") or
                                 host=="craigslist.org" or host.endswith(".craigslist.org")):
        return None
    if lane == "auction" and not (host=="govdeals.com" or host.endswith(".govdeals.com")):
        return None
    if not direct and not tags and not AUCTION.search(combined):
        return None
    return dict(url=url,title=title,region=region,leadTags=tags,query=query,
                disposition="review-candidate" if direct else "private-lead-only",
                source="agent-reach")

def search(exe, region, lane, query):
    argv=[exe,"web","search",query,"--limit","6","--timeout","15"]
    try:
        result=subprocess.run(argv, capture_output=True, text=True, timeout=22, check=False)
        data=json.loads(result.stdout)
        if not data.get("ok") or result.returncode:
            error=(data.get("error") or {}).get("code","provider error")
            return {"region":region,"lane":lane,"query":query,"status":"unavailable","error":str(error)[:80]}, []
        if not isinstance(data.get("items"),list):
            raise ValueError("unexpected provider response")
        hits=[r for i in data["items"] if (r:=make_lead(i,region,lane,query))]
        return {"region":region,"lane":lane,"query":query,"status":"searched" if hits else "unverified",
                "rawResults":len(data["items"]),"retained":len(hits)},hits
    except (OSError,ValueError,subprocess.TimeoutExpired) as exc:
        return {"region":region,"lane":lane,"query":query,"status":"unavailable","error":type(exc).__name__},[]

def run(exe, output, queries=None):
    attempts=[]
    leads={}
    queries=queries if queries is not None else plan()
    # Social path runs as public web search, never a login or browser session.
    if queries == plan():
        queries=queries+[("WA","social","site:reddit.com/r/ Washington Oregon unique abandoned school church land property for sale"),
                         ("OR","social","site:craigslist.org Oregon Washington former school church off grid real estate for sale"),
                         ("OR","social","site:facebook.com Oregon Washington abandoned church school property sale public post")]
    for region,lane,query in queries:
        attempt, rows=search(exe,region,lane,query)
        attempts.append(attempt)
        for row in rows:
            old=leads.get(row["url"])
            if not old or (old["disposition"]!="review-candidate" and row["disposition"]=="review-candidate"):
                leads[row["url"]]=row
        # Save after every call so a time-limited job retains its progress.
        report=dict(date=day(),generatedAt=dt.datetime.now(dt.timezone.utc).isoformat(),
                    version=VERSION,provider="Agent Reach public web / Exa",planned=len(queries),
                    attempts=attempts,leads=list(leads.values()),complete=False)
        output.parent.mkdir(parents=True,exist_ok=True)
        output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
        # Hosted free service limits are not a reason to retry repeatedly.
        if attempt.get("error") in {"RATE_LIMITED","HTTP_429"}:
            break
    if output.exists():
        report["complete"]=len(attempts)==len(queries) and all(a["status"]=="searched" for a in attempts)
        output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
        print(f"Agent Reach: {len(attempts)}/{len(queries)} attempts, {len(leads)} unverified leads")
    return report

def read_candidates(report, expected_day):
    """Revalidate the job boundary, and never consume prices, content or commands."""
    if not isinstance(report,dict) or report.get("date")!=str(expected_day) or report.get("version")!=VERSION:
        return []
    rows=[]
    if not isinstance(report.get("leads"),list):
        return rows
    for item in report["leads"][:100]:
        if not isinstance(item,dict) or item.get("disposition")!="review-candidate":
            continue
        url=clean_url(item.get("url"))
        if not url or not allowed_host(urlsplit(url).hostname) or not DIRECT_PATH.search(urlsplit(url).path):
            continue
        if item.get("region") not in {"OR","WA","CA","PR","MX","ES","FR","West","US"}:
            continue
        tags=item.get("leadTags",[])
        if not isinstance(tags,list):
            continue
        rows.append({"url":url,"region":item["region"],"title":str(item.get("title") or "")[:240],
                     "leadTags":[t for t in tags if isinstance(t,str) and ODD.fullmatch(t)][:12]})
    return rows

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe",default="agent-reach")
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--pilot",action="store_true",help="Only run the two PNW property searches")
    args=parser.parse_args()
    run(args.exe,args.output,plan()[:2] if args.pilot else None)
