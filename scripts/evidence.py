"""Gather current, property-level evidence for review; never changes the catalog."""
import concurrent.futures
import hashlib
import json
import re
import tempfile
from collections import defaultdict, deque
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from checkpoint import restore_all
from collect import url_key
from discover import ROOT, PRIVATE, fetch, is_maine_lead, is_excluded_island_apartment, read, save, today
from publish import git


def redact(value):
    """Public source pages sometimes embed map keys; retain no such tokens."""
    if isinstance(value,str):
        return re.sub(r'AIza[0-9A-Za-z_-]{30,}', '[redacted-public-map-key]', value)
    if isinstance(value,list):return [redact(v) for v in value]
    if isinstance(value,dict):return {k:redact(v) for k,v in value.items()}
    return value


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text=[]
        self.structured=[]
        self.meta={}
        self.canonical=None
        self.skip=0
        self.json_script=False
        self.buffer=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag in ('script','style'):
            self.skip+=1
            self.json_script=tag=='script' and a.get('type','').lower()=='application/ld+json'
            self.buffer=[]
        if tag=='meta' and a.get('content'):
            self.meta[a.get('property') or a.get('name') or '']=a['content']
        if tag=='link' and a.get('rel')=='canonical':
            self.canonical=a.get('href')
        if tag in ('li','dt','dd','p','h1','h2','h3','tr','br','div'):
            self.text.append('\n')
    def handle_endtag(self,tag):
        if tag in ('script','style'):
            if self.json_script:
                try:self.structured.append(json.loads(''.join(self.buffer)))
                except ValueError:pass
            self.skip=max(0,self.skip-1)
            self.json_script=False
    def handle_data(self,data):
        if self.json_script:self.buffer.append(data)
        elif not self.skip:self.text.append(data)


def snapshot(task):
    result=dict(task,checkedAt=datetime.now(timezone.utc).isoformat())
    try:
        final,mime,body=fetch(task['url'])
        if mime not in ('text/html','application/xhtml+xml'):
            raise ValueError('not an HTML property advertisement')
        markup=body.decode(errors='replace')
        if re.search(r'cf-chl-|checking your browser|enable javascript and cookies to continue|<title>[^<]*(?:just a moment|access denied)',markup,re.I):
            raise ValueError('source access challenge')
        page=Page()
        page.feed(markup)
        lines=[' '.join(s.split()) for s in ''.join(page.text).splitlines()]
        plain='\n'.join(s for s in lines if s)
        if len(plain)<180:raise ValueError('insufficient property content')
        result.update(status='opened; evidence review required',final=final,
                      canonical=urljoin(final,page.canonical) if page.canonical else None,
                      sha256=hashlib.sha256(body).hexdigest(),meta=page.meta,
                      structured=page.structured,text=plain[:80000])
    except Exception as exc:
        result.update(status='unverified',error=str(exc))
    return redact(result)


from fair_queue import REGION_ORDER, round_robin


def candidates(limit=40):
    known={url_key(r['url']) for name in ('listings.json','archived-listings.json')
           for r in read(ROOT/name,[]) if r.get('url')}
    queue={url_key(r['url']):dict(r, _lead_day=p.name[:10]) for p in sorted(PRIVATE.glob('*-all-leads.json'))
           for r in read(p,[]) if r.get('url') and not (is_maine_lead(r) or is_excluded_island_apartment(r))
           and url_key(r['url']) not in known}
    unusual=re.compile(r'camp|resort|mill|moulin|école|school|gare|station|island|isla|molino|aldea|river|creek|brook|waterfront|cabañ|parador|beach|playa|finca|retreat|nursery|hatchery|lodge|church|chapel|grange|ghost.town|post.office|former|barn|off.grid|cabin|motel|cannabis|greenhouse|iglesia|escuela',re.I)
    # Recently attempted unresolved leads stay eligible, but don't repeatedly
    # crowd out other properties when the review budget is finite.
    last_review = {}
    for p in sorted((PRIVATE / "evidence").glob("*/*/index.json")):
        for item in read(p, {}).get("properties", []):
            if item.get("kind") == "discovery" and item.get("url"):
                last_review[url_key(item["url"])] = p.parent.parent.name
    distinctive = re.compile(r"camp|resort|mill|moulin|école|school|gare|station|molino|aldea|parador|retreat|nursery|hatchery|lodge|motel|balneario|church|chapel|grange|ghost.town|post.office|former|barn|off.grid|cannabis|greenhouse|iglesia|escuela", re.I)
    dwelling = re.compile(r"cabin|house|home|cottage|bungalow|villa|maison|casa|vivienda|cabañ", re.I)
    def label(row):
        # The URL and limited search hints help surface address-only titles.
        # This is triage, not proof that a property qualifies.
        return " ".join([row.get("title") or "",urlsplit(row["url"]).path.replace("-"," "),
                         *[t for t in row.get("leadTags",[]) if isinstance(t,str)]])
    def priority(row):
        title = label(row)
        return (bool(last_review.get(url_key(row["url"]))),
                0 if distinctive.search(title) else 1 if unusual.search(title) else 2 if dwelling.search(title) else 3,
                last_review.get(url_key(row["url"]), ""),
                -int(row.get("_lead_day", "0000-00-00").replace("-", "")),
                row["url"])
    groups=defaultdict(list)
    for row in sorted(queue.values(), key=priority):
        host=urlsplit(row['url']).hostname or ''
        path=urlsplit(row['url']).path
        if not re.search(r'/(?:listing|listings|property|properties|propriete|bien|annonce|annonces|detail-annonce|inmueble|inmuebles|propiedades|homes-for-sale|commercial-for-sale|realestateandhomes-detail|homedetails)/|/property-search/detail/|/(?:home|land)/\d+|/comprar/vivienda/|/ad/ventes_immobilieres/|/propiedad/|/detail-|/lid-|/pid_[0-9]+|/realestate/details/[0-9]+',path,re.I):
            continue
        # Reject obvious inventory indexes and rental searches, but don't require
        # the property address itself to contain words such as "campground."
        if re.search(r'/(?:sale|sold|rent|search|location|category|index)(?:/)?$',path,re.I):
            continue
        if re.search(r'\b(?:for rent|a louer|en alquiler|en renta|rental listing)\b',row.get('title',''),re.I):
            continue
        price=re.search(r'\$([\d,]+)',row.get('title',''))
        if price and float(price[1].replace(',',''))>250000:continue
        title=label(row)
        # Reserve the remaining queue for specific-address ads and credible
        # inventory links even when the title is just an address.
        addressish=bool(re.search(r'\d+[- /][a-z]|\b(?:MLS|lot|parcel|carr|calle)\b',title,re.I))
        direct_id=bool(re.search(r'(?:/\d{5,}|_zpid|/lid-|/pid_|/detail-|/\d{5,}-)',path,re.I))
        if not (unusual.search(title) or dwelling.search(title) or addressish or direct_id):continue
        groups[(row.get('region','US'),host)].append(row)
    # Balance hosts within each region, then balance regions. Regions with
    # many domains must not receive more first-pass slots than other regions.
    per_region = defaultdict(list)
    for (region, host), rows in groups.items():
        per_region[region].extend(rows)
    ordered = []
    for region, rows in per_region.items():
        ordered.extend(round_robin(sorted(rows, key=priority),
                                   lambda row: urlsplit(row["url"]).hostname or ""))
    selected = []
    for row in round_robin(ordered, lambda row: row.get("region", "US"), REGION_ORDER):
        if len(selected) >= limit:
            break
        row = {k: v for k, v in row.items() if k != "_lead_day"}
        selected.append(dict(row, kind="discovery"))
    return selected


def persist(paths):
    for attempt in range(4):
        git(ROOT,'fetch','origin','main')
        with tempfile.TemporaryDirectory() as temp:
            checkout=Path(temp)/'evidence'
            git(ROOT,'worktree','add','--detach',str(checkout),'origin/main')
            try:
                for path in paths:
                    dest=checkout/path.relative_to(ROOT)
                    if dest.exists():
                        if dest.read_bytes()!=path.read_bytes():raise ValueError('immutable evidence conflict')
                        continue
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    dest.write_bytes(path.read_bytes())
                if not git(checkout,'status','--porcelain'):return
                git(checkout,'add','research/pipeline')
                git(checkout,'commit','-m','Save property-level review evidence [skip netlify]')
                try:
                    git(checkout,'push','origin','HEAD:main')
                    return
                except Exception:
                    if attempt==3:raise
            finally:git(ROOT,'worktree','remove','--force',str(checkout))


def gather():
    import os
    restore_all('all')
    batch=f"{os.environ.get('GITHUB_RUN_ID','manual')}-{os.environ.get('GITHUB_RUN_ATTEMPT','1')}"
    folder=PRIVATE/'evidence'/str(today())/batch
    tasks=[dict(kind='existing',id=r['id'],url=r['url']) for r in read(ROOT/'listings.json')]
    from verification_lookup import read_lookup
    from reach_discovery import clean_url
    lookup, extra = read_lookup(os.environ.get("LANDLESS_ALTERNATE_LOOKUP",""),today())
    known={url_key(r["url"]) for name in ("listings.json","archived-listings.json")
           for r in read(ROOT/name,[]) if r.get("url")}
    # Reserve a bounded part of candidate review for fresh alternate-source
    # pairs, with normal fair-queue slots preserved for all regions.
    extra=[r for r in extra if url_key(r["url"]) not in known and not (is_maine_lead(r) or is_excluded_island_apartment(r))]
    chosen=[]; seen=set(known)
    for row in extra[:10]+candidates():
        key=url_key(row["url"])
        if key not in seen:
            chosen.append(row);seen.add(key)
        if len(chosen)>=40:break
    tasks+=chosen
    def with_alternates(task):
        primary=snapshot(task)
        links=lookup.get(clean_url(task["url"]),[])
        if links:
            primary["alternateEvidence"]=[snapshot(dict(url=u,kind="alternate")) for u in links[:3]]
        return primary
    paths=[]
    summary=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        for item in pool.map(with_alternates,tasks):
            name=hashlib.sha256(item['url'].encode()).hexdigest()[:20]+'.json'
            path=folder/name
            save(path,item)
            paths.append(path)
            summary.append(dict(url=item['url'],kind=item['kind'],status=item['status'],
                                error=item.get('error'),path=str(path.relative_to(ROOT)),
                                structuredTypes=[str(n.get('@type')) for v in item.get('structured',[]) for n in (v if isinstance(v,list) else [v]) if isinstance(n,dict)],
                                preview=item.get('text','')[:700]))
    index=folder/'index.json'
    save(index,dict(date=str(today()),batch=batch,properties=summary,publicationDecisions=False))
    paths.append(index)
    persist(paths)
    print(json.dumps(dict(index=str(index.relative_to(ROOT)),attempted=len(tasks),opened=sum(r['status'].startswith('opened') for r in summary))))


if __name__=='__main__':gather()

