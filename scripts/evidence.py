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


def candidates(limit=40):
    known={url_key(r['url']) for name in ('listings.json','archived-listings.json')
           for r in read(ROOT/name,[]) if r.get('url')}
    queue={url_key(r['url']):r for p in sorted(PRIVATE.glob('*-all-leads.json'))
           for r in read(p,[]) if r.get('url') and not (is_maine_lead(r) or is_excluded_island_apartment(r))
           and url_key(r['url']) not in known}
    unusual=re.compile(r'camp|resort|mill|moulin|école|school|gare|station|island|isla|molino|aldea|river|creek|brook|waterfront|cabañ|parador|beach|playa|finca|retreat|nursery|hatchery|lodge',re.I)
    groups=defaultdict(list)
    for row in queue.values():
        host=urlsplit(row['url']).hostname or ''
        if not re.search(r'/(?:listing|listings|property|properties|propriete|bien|annonce|homes-for-sale|realestateandhomes-detail|homedetails)/',urlsplit(row['url']).path,re.I):
            continue
        price=re.search(r'\$([\d,]+)',row.get('title',''))
        if price and float(price[1].replace(',',''))>250000:continue
        title = row.get('title', '')
        island_home = row.get('region') in {'SX', 'VI'} and re.search(
            r'\b(?:houses?|cottages?|bungalows?|villas?|homes?|townhouses?)\b', title, re.I)
        if not island_home and not unusual.search(title):continue
        groups[(row.get('region','US'),host)].append(row)
    groups={k:deque(v) for k,v in sorted(groups.items())}
    selected=[]
    while groups and len(selected)<limit:
        for key in list(groups):
            row=groups[key].popleft()
            selected.append(dict(row,kind='discovery'))
            if not groups[key]:del groups[key]
            if len(selected)>=limit:break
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
    tasks+=candidates()
    paths=[]
    summary=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        for item in pool.map(snapshot,tasks):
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
