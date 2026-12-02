"""Independent regional discovery jobs. Save each result before starting another page."""
import concurrent.futures
import hashlib
import html
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
from collections import deque

from discover import PRIVATE, ROOT, fetch, read, save, today

AREAS = {
    "OR": ["Oregon"], "WA": ["Washington state"], "CA": ["Northern California"],
    "West": ["New Mexico", "Nevada", "Colorado", "Arizona"],
    "US": ["Maine", "Vermont", "New York state", "Great Lakes", "warm inland southern USA"],
    "FR": ["France"], "ES": ["España"], "MX": ["México"], "PR": ["Puerto Rico"],
}
SUBAREAS = {"OR":["Oregon coast","Wallowa County Oregon","Rogue River Oregon","Umpqua Oregon"],
    "WA":["Olympic Peninsula Washington","Columbia Gorge Washington","eastern Washington"],
    "CA":["Humboldt County California","Trinity County California","Mendocino County California","Shasta County California","Siskiyou County California"],
    "FR":["Bretagne","Normandie","Limousin","Centre-Val de Loire","Occitanie"],
    "ES":["Galicia","Asturias","Andalucía"],"MX":["Yucatán","Campeche","Jalisco","Nayarit"],
    "PR":["oeste de Puerto Rico","sur de Puerto Rico","norte de Puerto Rico","este de Puerto Rico"]}
RESORTS = ["former campground", "former RV park", "former fishing resort",
           "former summer camp", "closed hot springs resort", "former mobile home park",
           "church camp", "scout camp", "cabin court", "campground liquidation"]
DOMESTIC = RESORTS + ["waterfront acreage", "burned homesite utilities", "former cannabis farm",
    "retreat center", "former fish hatchery", "former plant nursery", "ghost town",
    "former company town", "railroad settlement", "western movie ranch", "multi building village",
    "former roadside attraction", "former motel", "former drive-in theater", "former roadside zoo",
    "former miniature golf", "multiple dwellings", "multi parcel waterfront", "waterfront homestead",
    "river island", "former school", "former mill", "river swimming hole", "surplus real estate auction",
    "bankruptcy real estate sale", "nonprofit camp property", "county tax foreclosure property", "owner listed riverfront", "commercial property with residence", "waterfront price reduced", "closed lodge redevelopment"]
LOCAL = {
    "FR": ("à vendre", ["ancien moulin avec habitation", "ancienne école avec logement", "ancienne gare", "hameau",
                        "maison troglodyte", "maison éclusière", "ancien camping avec logement", "maison bord de rivière", "vente notariale"]),
    "MX": ("se vende USD", ["casa frente al mar", "cabañas con terreno", "antiguo balneario con vivienda", "rancho con río", "casa cerca playa", "posada en venta"]),
    "ES": ("en venta", ["aldea con casa", "molino con vivienda", "balneario con alojamiento", "casa cerca playa", "casa rural junto al río", "subasta vivienda"]),
    "PR": ("en venta", ["antiguo parador", "finca con casa", "casa cerca playa", "campamento con cabañas", "antiguo motel"]),
}
GROUPS = {"Spain":"ES","France":"FR","Mexico":"MX","PR":"PR","casalerta.com":"PR",
          "remax-realrealtypr.com":"PR","grupocountryhomes.com":"ES","realtyofmaine.com":"US",
          "des.wa.gov":"WA","oregon.gov":"OR","oregonsheriffs.org":"OR","dgs.ca.gov":"CA","siskiyoucounty.gov":"CA"}

def plan(day, scope, region=None, category=None):
    areas = list(AREAS) if scope == "all" else ["OR","WA","CA"]
    sources = read(ROOT/"research/source-coverage/2026-11-30-manual.json")["sources"] + read(PRIVATE/"sources.json",[])
    for area in areas:
        if region and area != region:
            continue
        suffix, terms = LOCAL.get(area, ("for sale", RESORTS if scope=="resorts" else DOMESTIC))
        for where in AREAS[area]+SUBAREAS.get(area,[]):
            for term in terms:
                if category is None or category==term:
                    yield area, f"{where} {term} {suffix}"
            if category is None or category=="history":
                yield area, f"{where} historical closure former resort name"
        if category in (None,"history"):
            for row in read(PRIVATE/"watchlist.json",[]):
                if row.get("region")==area or (not row.get("region") and AREAS[area][0].lower() in row.get("name","").lower()):
                    yield area, '"'+row["name"]+'" property price sale auction'
        if category not in (None,"sources"):
            continue
        for s in sources:
            domain=s["domain"]
            match=GROUPS.get(domain,GROUPS.get(s["region"],s["region"]))
            if area!=match and (match in AREAS or area in LOCAL):
                continue
            term=LOCAL[area][1][0] if area in LOCAL else ("campground" if scope=="resorts" else "waterfront real estate")
            yield area, f"site:{domain} {AREAS[area][0]} {term} {suffix}"

def page(query, number, engine):
    if engine=="duckduckgo":
        url="https://html.duckduckgo.com/html/?"+urllib.parse.urlencode({"q":query,"s":number*30})
        body=fetch(url)[2].decode(errors="replace")
        rows=[]
        for attrs,label in re.findall(r"<a\b([^>]*)>(.*?)</a>",body,re.I|re.S):
            if "result__a" not in attrs:continue
            href=re.search(r'href="([^"]+)"',attrs)
            if not href:continue
            dest=html.unescape(href[1])
            link=urllib.parse.parse_qs(urllib.parse.urlsplit(dest).query).get("uddg",[dest])[0]
            rows.append((html.unescape(re.sub("<[^>]+>","",label)),link))
        return rows
    if engine=="brave":
        url="https://search.brave.com/search?"+urllib.parse.urlencode({"q":query,"offset":number})
        _,_,body=fetch(url)
        # The public result metadata includes the direct URL even when the HTML link is a redirect.
        pairs=re.findall(r'title:("(?:[^"\\]|\\.)*"),url:("(?:[^"\\]|\\.)*"),(?:meta_url:|full_title:)',body.decode(errors="replace"))
        rows=[]
        for title,link in pairs:
            try: rows.append((json.loads(title),json.loads(link)))
            except ValueError: continue
        return rows
    url="https://www.bing.com/search?"+urllib.parse.urlencode({"q":query,"format":"rss","first":1+10*number})
    root=ET.fromstring(fetch(url)[2])
    return [(e.findtext("title",""),e.findtext("link","")) for e in root.findall(".//item")]

def search(job):
    area,q,number=job
    attempts=[]
    domain=q.split()[0][5:] if q.startswith("site:") else None
    for engine in ("brave","duckduckgo","bing"):
        try:
            rows=page(q,number,engine)
            hits={}
            for title,url in rows:
                host=urllib.parse.urlsplit(url).hostname or ""
                if not url.startswith(("https://","http://")) or (domain and host!=domain and not host.endswith("."+domain)):
                    continue
                if re.search(r"camp|sale|resort|park|lodge|acre|land|property|real estate|casa|vente|vendre|inmobili|venta|historic|closed|auction|surplus|realty|immob|molino|terrain|retreat|waterfront",title+" "+url,re.I):
                    hits[url]={"title":title,"url":url,"region":area}
            attempts.append({"engine":engine,"matches":len(hits)})
            if hits: return list(hits.values()),attempts
        except Exception as exc:
            attempts.append({"engine":engine,"error":str(exc)})
    return [],attempts

def discover(scope, region=None, category=None, workers=6, checkpoint=None):
    folder=PRIVATE/"jobs"/str(today())/scope
    todo=deque()
    prior_days=sorted((PRIVATE/"jobs").glob("????-??-??"))
    if category is None:
        for prior in prior_days:
            if prior.name>=str(today()):continue
            for path in (prior/scope).glob((region or "*")+"/*.json"):
                state=read(path)
                if state.get("next",0)>0 and not state.get("done"):
                    todo.append((path,state))
    for area,q in dict.fromkeys(plan(today(),scope,region,category)):
        path=folder/area/(hashlib.sha256(q.encode()).hexdigest()[:20]+".json")
        state=read(path,{"query":q,"area":area,"pages":[],"results":{},"done":False})
        if state["done"]:
            yield from state["results"].values()
        else:
            yield from state["results"].values()
            todo.append((path,state))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        active={}
        while todo or active:
            while todo and len(active)<workers:
                path,state=todo.popleft()
                number=state.get("next",0)
                active[pool.submit(search,(state["area"],state["query"],number))]=(path,state,number)
            finished,_=concurrent.futures.wait(active,return_when=concurrent.futures.FIRST_COMPLETED)
            for future in finished:
                path,state,number=active.pop(future)
                rows,attempts=future.result()
                novel=[r for r in rows if r["url"] not in state["results"]]
                state["results"].update({r["url"]:r for r in novel})
                state["pages"].append({"number":number,"attempts":attempts})
                if novel:
                    state["next"]=number+1
                    todo.append((path,state))
                elif rows:
                    state["done"]=True
                # Empty or blocked pages stay retryable on the next invocation.
                save(path,state)
                if checkpoint:
                    checkpoint(path,state)
                yield from novel
