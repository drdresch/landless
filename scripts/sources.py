"""Visit mandatory source inventories directly and return property links for verification."""
import concurrent.futures
import re
import time
import urllib.error
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urljoin,urlsplit
from discover import ROOT,PRIVATE,fetch,is_maine_lead,is_excluded_island_apartment,read,save,today
from regions import AREAS,source_region
from fair_queue import REGION_ORDER, round_robin

class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links=[]
        self.next_pages=set()
        self.href=None
        self.label=[]
    def handle_starttag(self,tag,attrs):
        attributes = dict(attrs)
        href = attributes.get("href")
        if tag in ("a", "link") and href and "next" in (attributes.get("rel") or "").lower().split():
            self.next_pages.add(href)
        if tag=="a":
            self.href=href
            self.label=[]
    def handle_data(self,data):
        if self.href:self.label.append(data.strip())
    def handle_endtag(self,tag):
        if tag=="a" and self.href:
            self.links.append((self.href," ".join(self.label)))
            self.href=None

def host(url):
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")

DETAIL = re.compile(
    r"/(?:listing|listings|property|properties|propiedad|propiedades|inmueble|inmuebles|annonce|annonces|detail-annonce|bien|homes-for-sale)/[^/]+|/detail-[^/]+|"
    r"/(?:homedetails|realestateandhomes-detail|rv-parks|mobile-home-parks)/[^/]+|"
    r"/land/\d+|/home/\d+|/idx/[^/?]+-mls_[^/?]+", re.I)
DIRECTORY = re.compile(
    r"properties for sale|campgrounds for sale|current listings|our listings|biens à vendre|"
    r"nuestras propiedades|surplus real property|search listings|all properties|"
    r"browse listings|land for sale|annonces immobilières|inmuebles en venta", re.I)
CHALLENGE = re.compile(
    r"<title>[^<]*(just a moment|access denied|verify you are human)|"
    r"cf-chl-|enable javascript and cookies to continue|unusual traffic", re.I)

def retryable(error):
    if isinstance(error, urllib.error.HTTPError):
        return error.code in (408, 425, 429) or 500 <= error.code < 600
    return isinstance(error, (OSError, TimeoutError))

def inventory(s, prior=None, deadline=None, max_pages=8):
    domain=s["domain"]
    origin="https://"+domain
    prior=prior if prior and prior.get("version")==2 else {}
    todo=list(dict.fromkeys(prior.get("remaining",s.get("inventoryUrls") or [origin])))
    visits={row["url"]:row for row in prior.get("visits",[])}
    rows={row["url"]:row for row in prior.get("results",[])}
    attempted=set()
    failed=[]
    while todo and len(attempted)<max_pages:
        if deadline is not None and time.monotonic()>=deadline:
            break
        url=todo.pop(0)
        if url in attempted or (url in visits and "links" in visits[url]):
            continue
        if is_maine_lead({"url": url, "region": s["region"]}):
            continue
        if urlsplit(url).scheme!="https" or host(url)!=host(origin):
            continue
        attempted.add(url)
        attempts=0
        for attempt in range(2):
            attempts+=1
            try:
                final,mime,body=fetch(url)
                if host(final)!=host(origin):
                    visits[url]={"url":url,"redirect":final,"attempts":attempts}
                    failed.append(url)
                    break
                if mime not in ("text/html","application/xhtml+xml"):
                    raise ValueError("not an HTML inventory")
                markup=body.decode(errors="replace")
                if CHALLENGE.search(markup):
                    raise ValueError("blocked or challenge page")
                parser=Links()
                parser.feed(markup)
                if not parser.links:
                    raise ValueError("empty or unsupported inventory format")
                visits[url]={"url":url,"final":final,"links":len(parser.links),"attempts":attempts}
                following=set(parser.next_pages)
                for href,label in parser.links:
                    link=urljoin(final,href).split("#")[0]
                    if host(link)!=host(origin) or urlsplit(link).scheme!="https":
                        continue
                    if is_maine_lead({"url": link, "title": label, "region": s["region"]}):
                        continue
                    if re.fullmatch(r"next(?: page)?[ »›→]*|suivant[e »›]*|siguiente[ »›]*",label,re.I):
                        following.add(href)
                    elif url==origin and DIRECTORY.search(label):
                        following.add(href)
                    elif DETAIL.search(urlsplit(link).path):
                        row = {"url": link, "title": label, "region": s["region"], "source": domain}
                        if not is_excluded_island_apartment(row):
                            rows[link] = row
                for href in sorted(following):
                    link=urljoin(final,href).split("#")[0]
                    if (host(link)==host(origin) and urlsplit(link).scheme=="https"
                            and link not in attempted and link not in visits and link not in todo):
                        todo.append(link)
                break
            except Exception as exc:
                visits[url]={"url":url,"error":str(exc),"attempts":attempts}
                if attempt==0 and retryable(exc) and (deadline is None or time.monotonic()+0.5<deadline):
                    # Rate limiting is retried on a later invocation, not immediately.
                    if not (isinstance(exc,urllib.error.HTTPError) and exc.code==429):
                        time.sleep(0.5)
                        continue
                failed.append(url)
                break
    return {"version":2,"updatedAt":datetime.now(timezone.utc).isoformat(),
            "visits":list(visits.values()),"results":list(rows.values()),
            "remaining":list(dict.fromkeys(todo+failed))}

def configured_sources(scope):
    items=read(ROOT/"research/source-coverage/2026-11-30-manual.json")["sources"] + read(PRIVATE/"sources.json",[])
    sources={}
    for item in items:
        if is_maine_lead(item) or is_excluded_island_apartment(item):
            continue
        domain=item["domain"]
        region=source_region(item)
        if scope=="resorts" and region not in {"OR","WA","CA"} and item["region"] not in {"US rural","US specialty","Public","Follow-up"}:
            continue
        if region not in AREAS:region="US"
        sources[domain]=dict(item,region=region)
    return sources

def run(scope,workers=6,sync=False,deadline=None):
    from checkpoint import Checkpoints
    journal=Checkpoints(scope,sync)
    path=PRIVATE/(str(today())+"-"+scope+"-inventory.json")
    state=read(path,{})
    sources=configured_sources(scope)
    # Schedule a source from each region before another source from a region.
    ordered = list(round_robin(sources.items(), lambda item: item[1]["region"], REGION_ORDER))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        jobs={pool.submit(inventory,s,state.get(d),deadline):d for d,s in ordered
              if state.get(d,{}).get("version")!=2 or state[d].get("remaining")}
        for job in concurrent.futures.as_completed(jobs):
            row=job.result()
            if not row["visits"] and deadline is not None:
                continue
            state[jobs[job]]=row
            save(path,state)
            journal.add(path,{jobs[job]:state[jobs[job]]})
            if len(journal.events.get(path.name,{}))>=20:journal.flush()
    journal.flush()
    if journal.errors:raise RuntimeError(str(journal.errors))
    return [row for domain in sources for row in state.get(domain, {}).get("results", [])
            if not (is_maine_lead(row) or is_excluded_island_apartment(row))]
