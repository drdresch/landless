"""Independent regional discovery jobs. Save each result before starting another page."""
import concurrent.futures
import hashlib
import html
import json
import re
import time
import threading
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET
from collections import deque
from fair_queue import REGION_ORDER, round_robin
from datetime import datetime, timezone

from discover import PRIVATE, ROOT, fetch, is_maine_lead, is_excluded_island_apartment, read, save, today

AREAS = {
    "OR": ["western Oregon", "Oregon coast", "Willamette Valley Oregon", "western Cascade foothills Oregon", "Oregon"], "WA": ["western Washington", "southwest Washington", "Olympic Peninsula Washington", "Puget Sound Washington", "Washington state"], "CA": ["Northern California"],
    "West": ["New Mexico", "Nevada", "Colorado", "Arizona"],
    "US": ["Vermont", "New York state", "Great Lakes", "warm inland southern USA"],
    "FR": ["France"], "ES": ["España"], "MX": ["México"], "PR": ["Puerto Rico"],
}
SUBAREAS = {"OR":["Oregon coast","Wallowa County Oregon","Rogue River Oregon","Umpqua Oregon"],
    "WA":["Olympic Peninsula Washington","Columbia Gorge Washington","eastern Washington"],
    "CA":["Humboldt County California","Trinity County California","Mendocino County California","Shasta County California","Siskiyou County California"],
    "FR":["Bretagne","Normandie","Limousin","Centre-Val de Loire","Occitanie"],
    "ES":["Galicia","Asturias","Andalucía"],"MX":["Yucatán","Campeche","Jalisco","Nayarit"],
    "PR":["oeste de Puerto Rico","sur de Puerto Rico","norte de Puerto Rico","este de Puerto Rico"],
    }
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
          "remax-realrealtypr.com":"PR","grupocountryhomes.com":"ES",
          "des.wa.gov":"WA","oregon.gov":"OR","oregonsheriffs.org":"OR","dgs.ca.gov":"CA","siskiyoucounty.gov":"CA"}

SOURCE_GROUP_REGIONS = {"US rural": "US", "US specialty": "US", "Public": "US", "Follow-up": "US"}

def source_region(item):
    label=item["region"]
    return GROUPS.get(item["domain"].removeprefix("www."),GROUPS.get(label,SOURCE_GROUP_REGIONS.get(label,label)))

def is_excluded_query(area, query):
    domain = query.split()[0][5:] if query.startswith("site:") else ""
    row = {"region": area, "title": query, "domain": domain}
    return is_maine_lead(row) or is_excluded_island_apartment(row)

def plan(day, scope, region=None, category=None):
    areas = list(AREAS) if scope == "all" else ["OR","WA","CA"]
    sources = read(ROOT/"research/source-coverage/2026-11-30-manual.json")["sources"] + read(PRIVATE/"sources.json",[])
    sources = [source for source in sources if not (is_maine_lead(source) or is_excluded_island_apartment(source))]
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
                if not (is_maine_lead(row) or is_excluded_island_apartment(row)) and (row.get("region")==area or (not row.get("region") and AREAS[area][0].lower() in row.get("name","").lower())):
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

FOCUSED = [
    "former campground or former RV park", "former church camp or scout camp",
    "closed resort or cabin court", "riverfront cabin or waterfront homestead",
    "former school or former mill", "former cannabis farm or closed nursery",
    "former church or grange hall", "old post office or ghost town property",
    "former motel or roadside attraction", "waterfront or camp property auction",
]

def focused_plan(day, scope, region=None, category=None):
    """Balanced daily baseline, with a domain query for each configured source."""
    from sources import configured_sources
    areas=list(AREAS) if scope=="all" else ["OR","WA","CA"]
    for area in areas:
        if region and area!=region:
            continue
        if area in LOCAL:
            suffix,terms=LOCAL[area]
        else:
            suffix,terms="for sale",FOCUSED if scope=="all" else RESORTS
        for term in terms:
            if category is None or category==term:
                for where in AREAS[area]:
                    yield area,f"{where} {term} {suffix}"
        if category in (None,"history"):
            for row in read(PRIVATE/"watchlist.json",[]):
                if row.get("region")==area and row.get("name") and not (is_maine_lead(row) or is_excluded_island_apartment(row)):
                    yield area,f'"{row["name"]}" property price sale auction'
        if category not in (None,"sources"):
            continue
        # Assign shared US portals once, but keep the original source-specific
        # geographic terms. Use the matching language for foreign domains.
        for domain,source in configured_sources(scope).items():
            broad_resort=scope=="resorts" and area=="OR" and source["region"]=="US"
            if area!=source["region"] and not broad_resort:
                continue
            # Do not recycle the historical November Klamath-specific portal query.
            # Shared rural portals need broad eligible-region terms; specialist
            # and international domains retain their relevant property vocabulary.
            query=source.get("query") or f"{AREAS[area][0]} {terms[0]} {suffix}"
            if "klamath river" in query.lower():
                query="riverfront cabin acreage former homesite for sale price reduced western US Oregon Washington Northern California Colorado New Mexico"
            yield area,f"site:{domain} {query}"

class SearchRows(list):
    def __init__(self,rows,confirmed_empty=False):
        super().__init__(rows)
        self.confirmed_empty=confirmed_empty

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
        marker=bool(re.search(r'class=["\'][^"\']*\bno-results\b',body,re.I)
                    and re.search(r"no results found|no more results",body,re.I))
        return SearchRows(rows,confirmed_empty=not rows and marker)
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

# A provider that refuses or times out should not consume every region's budget.
_ENGINE_COOLDOWN = {}
_ENGINE_LOCK = threading.Lock()


def search(job):
    area,q,number=job
    attempts=[]
    domain=q.split()[0][5:].lower().removeprefix("www.") if q.startswith("site:") else None
    for engine in ("brave","duckduckgo","bing"):
        with _ENGINE_LOCK:
            cooling = _ENGINE_COOLDOWN.get(engine, 0) > time.monotonic()
        if cooling:
            attempts.append({"engine": engine, "error": "provider cooldown after rate limit or timeout"})
            continue
        try:
            rows=page(q,number,engine)
            hits={}
            for title,url in rows:
                host=(urllib.parse.urlsplit(url).hostname or "").removeprefix("www.")
                if not url.startswith(("https://","http://")) or (domain and host!=domain and not host.endswith("."+domain)):
                    continue
                path=urllib.parse.urlsplit(url).path
                if path in ("","/") and not domain:
                    continue
                if host in {"costco.com","support.google.com","travelandleisure.com","willamette.edu"}:
                    continue
                row = {"title": title, "url": url, "region": area}
                if not (is_maine_lead(row) or is_excluded_island_apartment(row)) and re.search(r"camp|sale|resort|park|lodge|acre|land|property|real estate|casa|vente|vendre|inmobili|venta|historic|closed|auction|surplus|realty|immob|molino|terrain|retreat|waterfront|condo|apartment|house|cottage",title+" "+url,re.I):
                    hits[url]=row
            attempt={"engine":engine,"matches":len(hits)}
            if getattr(rows,"confirmed_empty",False):
                attempt["confirmedEmpty"]=True
            attempts.append(attempt)
            if hits: return list(hits.values()),attempts
        except Exception as exc:
            attempts.append({"engine":engine,"error":str(exc)})
            code = getattr(exc, "code", None)
            if code in (403, 429) or "timed out" in str(exc).lower():
                with _ENGINE_LOCK:
                    _ENGINE_COOLDOWN[engine] = time.monotonic() + (300 if code in (403, 429) else 60)
    return [],attempts

def discover(scope, region=None, category=None, workers=6, checkpoint=None,
             deadline=None, page_limit=None, priority=False, planner=None, job_scope=None):
    job_scope=job_scope or scope
    folder=PRIVATE/"jobs"/str(today())/job_scope
    fresh=deque()
    resumed=deque()
    planned=dict.fromkeys((area, query) for area, query in (planner or plan)(today(),scope,region,category)
                          if not is_excluded_query(area, query))
    if priority and category is None:
        # Sample multiple categories in every region before long-tail local
        # variants; try catalog domains before exhausting all subareas.
        def rank(item):
            area,query=item
            where=AREAS[area][0]
            terms=LOCAL[area][1] if area in LOCAL else DOMESTIC
            selected=terms[:2] if area in LOCAL else [
                "former campground","former mill","former school","former cannabis farm","waterfront homestead"]
            if any(query.startswith(f"{where} {term} ") for term in selected):
                return 0
            if query.startswith("site:"):
                return 1
            if any(query.startswith(f"{w} ") for w in AREAS[area]):
                return 2
            return 3
        planned=dict.fromkeys(sorted(planned,key=rank))
    # Only the newest checkpoint for a query can require a retry. A failed
    # first page has no "next" field, but its saved attempts still count.
    seen=set()
    if category is None:
        previous=sorted((PRIVATE/"jobs").glob("????-??-??"),reverse=True)
        for prior in previous:
            if prior.name>=str(today()):continue
            for path in sorted((prior/job_scope).glob((region or "*")+"/*.json"),
                               key=lambda p:(not p.stem.endswith("-retry"),p.name)):
                state=read(path)
                key=(state["area"],state["query"])
                if key in seen or is_excluded_query(*key):continue
                seen.add(key)
                if state.get("done") or not state.get("pages"):continue
                area,q=key
                slug=hashlib.sha256(q.encode()).hexdigest()[:20]
                if key in planned and state.get("next",0)==0:continue
                current=folder/area/(slug+"-retry.json")
                if current.exists():
                    state=read(current)
                else:
                    for page in state["pages"]:
                        page.setdefault("date",prior.name)
                yield from (row for row in state["results"].values() if not (is_maine_lead(row) or is_excluded_island_apartment(row)))
                if not state["done"]:
                    resumed.append((current,state))
    for area,q in planned:
        path=folder/area/(hashlib.sha256(q.encode()).hexdigest()[:20]+".json")
        state=read(path,{"query":q,"area":area,"pages":[],"results":{},"done":False})
        yield from (row for row in state["results"].values() if not is_maine_lead(row))
        if not state["done"]:
            fresh.append((path,state))
    # Give every region a first pass before filling the queue with one
    # region's backlog. Preserve alternation between fresh work and retries.
    # First reserve one fresh query per region. Only then interleave older
    # retries, so a large historical backlog cannot consume the first pass.
    fresh = deque(round_robin(fresh, lambda item: item[1]["area"], REGION_ORDER))
    resumed = deque(round_robin(resumed, lambda item: item[1]["area"], REGION_ORDER))
    first = []
    covered = set()
    for item in list(fresh):
        area = item[1]["area"]
        if area not in covered:
            first.append(item)
            covered.add(area)
            fresh.remove(item)
    for item in list(resumed):
        area = item[1]["area"]
        if area not in covered:
            first.append(item)
            covered.add(area)
            resumed.remove(item)
    mixed = []
    while fresh or resumed:
        if fresh:
            mixed.append(fresh.popleft())
        if resumed:
            mixed.append(resumed.popleft())
    # Both first-pass groups are already in regional order. Re-sorting them
    # together can let a retry jump ahead of a fresh query.
    todo = deque(first)
    todo.extend(round_robin(mixed, lambda item: item[1]["area"], REGION_ORDER))
    page_counts={}
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        active={}
        while todo or active:
            while (todo and len(active)<workers
                   and (deadline is None or time.monotonic()<deadline)):
                path,state=todo.popleft()
                number=state.get("next",0)
                active[pool.submit(search,(state["area"],state["query"],number))]=(path,state,number)
            if not active:
                break
            finished,_=concurrent.futures.wait(active,return_when=concurrent.futures.FIRST_COMPLETED)
            for future in finished:
                path,state,number=active.pop(future)
                rows,attempts=future.result()
                page_counts[path]=page_counts.get(path,0)+1
                state.pop("pageLimitReached",None)
                novel=[r for r in rows if r["url"] not in state["results"]]
                state["results"].update({r["url"]:r for r in novel})
                state["pages"].append({"date":str(today()),"number":number,"attempts":attempts})
                if novel:
                    state["next"]=number+1
                    if page_limit is None or page_counts[path]<page_limit:
                        todo.append((path,state))
                    else:
                        # The configured budget is explicit; more pages may exist.
                        state["pageLimitReached"]=True
                elif rows or any(a.get("confirmedEmpty") for a in attempts):
                    state["done"]=True
                # Empty or blocked pages stay retryable on the next invocation.
                state["updatedAt"]=datetime.now(timezone.utc).isoformat()
                save(path,state)
                if checkpoint:
                    checkpoint(path,state)
                yield from novel

