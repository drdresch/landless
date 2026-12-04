"""Visit mandatory source inventories directly and return property links for verification."""
import concurrent.futures
import re
from html.parser import HTMLParser
from urllib.parse import urljoin,urlsplit
from discover import ROOT,PRIVATE,fetch,read,save,today
from regions import GROUPS,LOCAL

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

def inventory(s):
    domain=s["domain"]
    origin="https://"+domain
    todo=[origin]
    seen=set()
    rows={}
    visits=[]
    while todo:
        url=todo.pop(0)
        if url in seen:continue
        seen.add(url)
        try:
            final,mime,body=fetch(url)
            if host(final)!=host(origin):
                visits.append({"url":url,"redirect":final})
                continue
            if mime not in ("text/html","application/xhtml+xml"):
                raise ValueError("not an HTML inventory")
            parser=Links()
            parser.feed(body.decode(errors="replace"))
            if not parser.links:raise ValueError("empty or blocked page")
            visits.append({"url":url,"final":final,"links":len(parser.links)})
            for href in parser.next_pages:
                following=urljoin(final,href).split("#")[0]
                if host(following)==host(origin) and following not in seen:
                    todo.append(following)
            for href,label in parser.links:
                link=urljoin(final,href).split("#")[0]
                if host(link)!=host(origin) or urlsplit(link).scheme not in ("http","https"):continue
                path=urlsplit(link).path
                if re.search(r"/(?:listing|property|properties|inmueble|annonce|bien|landlots-for-sale|homes-for-sale)/[^/]+",path,re.I):
                    rows[link]={"url":link,"title":label,"region":s["region"]}
                elif re.fullmatch(r"next(?: page)?[ »›→]*|suivant[e »›]*|siguiente[ »›]*",label,re.I):
                    if link not in seen:todo.append(link)
                elif url==origin and re.search(r"properties for sale|campgrounds for sale|current listings|our listings|biens à vendre|nuestras propiedades|surplus real property",label,re.I):
                    todo.append(link)
        except Exception as exc:
            visits.append({"url":url,"error":str(exc)})
    return {"visits":visits,"results":list(rows.values())}

def configured_sources(scope):
    items=read(ROOT/"research/source-coverage/2026-11-30-manual.json")["sources"] + read(PRIVATE/"sources.json",[])
    sources={}
    for item in items:
        domain=item["domain"]
        region=GROUPS.get(domain,GROUPS.get(item["region"],item["region"]))
        if scope=="resorts" and region in {*LOCAL,"US","West"}:continue
        sources[domain]=dict(item,region=region)
    return sources

def run(scope,workers=6,sync=False):
    from checkpoint import Checkpoints
    journal=Checkpoints(scope,sync)
    path=PRIVATE/(str(today())+"-"+scope+"-inventory.json")
    state=read(path,{})
    sources=configured_sources(scope)
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        jobs={pool.submit(inventory,s):d for d,s in sources.items() if not state.get(d,{}).get("results")}
        for job in concurrent.futures.as_completed(jobs):
            state[jobs[job]]=job.result()
            save(path,state)
            journal.add(path,{jobs[job]:state[jobs[job]]})
            if len(journal.events.get(path.name,{}))>=20:journal.flush()
    journal.flush()
    if journal.errors:raise RuntimeError(str(journal.errors))
    return [row for item in state.values() for row in item["results"]]
