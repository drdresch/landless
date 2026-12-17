"""Find alternate URLs only, in the read-only Agent Reach job.

No price, status, or listing facts from search results enter verification.
"""
import argparse
import concurrent.futures
import hashlib
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit
from reach_discovery import clean_url, day
from crosscheck import supported, family

def lookup_targets(catalog, reach, prior, max_existing=12, max_new=10):
    existing_urls={clean_url(r.get("url")) for r in catalog}
    failed={clean_url(r.get("url")) for r in prior if r.get("result")=="unverified"}
    # Deterministic daily rotation, with known mismatches before healthy URLs.
    def key(r):return (clean_url(r.get("url")) not in failed,hashlib.sha256((day()+str(r.get("id",""))).encode()).hexdigest())
    rows=[]
    for r in sorted(catalog,key=key):
        if r.get("state") not in {"OR","WA"}:continue
        mls=str(r.get("mls",""))
        loc=r.get("location","")
        if not re.fullmatch(r"\d{5,15}",mls) and not re.match(r"\d+\s+[A-Za-z]",loc):continue
        if not clean_url(r.get("url")):continue
        query=(f"MLS {mls} " if re.fullmatch(r"\d{5,15}",mls) else "")+loc
        rows.append(dict(url=r["url"],region=r["state"],query=query[:220],kind="existing"))
        if len(rows)>=max_existing:break
    new=[]
    for r in reach.get("leads",[]):
        if r.get("disposition")!="review-candidate" or r.get("region") not in {"OR","WA"}:continue
        url=clean_url(r.get("url"))
        title=str(r.get("title",""))[:200]
        if url and (re.search(r"\d+\s+[A-Za-z]|MLS",title,re.I) or supported(url)):
            new.append(dict(url=url,region=r["region"],query=title,kind="discovery"))
    # Retry exact-address paths from the previous review, not generic pages.
    for r in prior:
        url=clean_url(r.get("url"))
        if not url or url in existing_urls or r.get("result")!="unverified":continue
        path=urlsplit(url).path
        match=re.search(r"(?:/|[-_])(OR|WA)(?:/|[-_])",path,re.I)
        if not match:continue
        words=re.sub(r"[^a-zA-Z0-9 ]"," ",path.replace("-"," ").replace("_"," "))
        if not re.search(r"\b\d+\s+[A-Za-z]",words):continue
        new.append(dict(url=url,region=match[1].upper(),query=" ".join(words.split())[:200],kind="discovery"))
    unique={}
    for r in new:
        if r["url"] not in existing_urls:unique.setdefault(r["url"],r)
    selected=sorted(unique.values(),key=lambda r:hashlib.sha256((day()+r["url"]).encode()).hexdigest())[:max_new]
    return rows+selected

def query(exe,target):
    found=[]
    # Separate domains, so the more popular portal cannot crowd out the other.
    for domain in ("redfin.com","coldwellbankerhomes.com"):
        q=f'site:{domain} {target["query"]} property listing MLS current status'
        try:
            p=subprocess.run([exe,"web","search",q,"--limit","4","--timeout","12"],capture_output=True,text=True,timeout=17,check=False)
            data=json.loads(p.stdout)
            if not isinstance(data,dict) or not data.get("ok") or p.returncode:continue
            for item in data.get("items",[]):
                if not isinstance(item,dict):continue
                u=supported(item.get("url"))
                if u and u not in found:found.append(u)
        except (OSError,ValueError,TypeError,subprocess.TimeoutExpired):continue
    origin=supported(target["url"])
    if origin and origin not in found:found.insert(0,origin)
    return dict(target,urls=found[:6])

def read_lookup(path,expected_day):
    try:r=json.loads(Path(path).read_text())
    except (OSError,ValueError,TypeError):return {},[]
    if not isinstance(r,dict) or r.get("date")!=str(expected_day) or not isinstance(r.get("targets"),list):return {},[]
    mapping={}; candidates={}
    def add(key,urls):
        candidates=list(dict.fromkeys(mapping.get(key,[])+[u for u in urls if u!=key]))
        buckets={src:[u for u in candidates if family(u)==src] for src in ("redfin","coldwell")}
        order=["coldwell","redfin"] if family(key)=="redfin" else ["redfin","coldwell"]
        balanced=[]
        while any(buckets.values()):
            for src in order:
                if buckets[src]:balanced.append(buckets[src].pop(0))
        mapping[key]=balanced[:3]
    for target in r["targets"][:30]:
        if not isinstance(target,dict) or not isinstance(target.get("urls"),list):continue
        original=clean_url(target.get("url"))
        if not original or target.get("region") not in {"OR","WA"}:continue
        urls=list(dict.fromkeys(u for raw in target["urls"][:6] if (u:=supported(raw))))
        # Never treat URL suggestions as evidence, even when the original is supported.
        add(original,urls)
        if target.get("kind")=="discovery" and len({family(u) for u in urls})>=2:
            for url in urls:
                add(url,urls)
                candidates[url]=dict(url=url,region=target["region"],kind="discovery",lanes=["alternate-lookup"])
    return mapping,list(candidates.values())

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--exe",required=True)
    p.add_argument("--catalog",type=Path,required=True)
    p.add_argument("--reach",type=Path,required=True)
    p.add_argument("--journal",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    catalog=json.loads(a.catalog.read_text())
    reach=json.loads(a.reach.read_text()) if a.reach.exists() else {}
    previous=sorted(a.journal.glob("*-all-review-*.json"))
    prior=json.loads(previous[-1].read_text()).get("dispositions",[]) if previous else []
    targets=lookup_targets(catalog,reach,prior)
    results=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for row in pool.map(lambda t:query(a.exe,t),targets):
            results.append(row)
            a.output.parent.mkdir(parents=True,exist_ok=True)
            a.output.write_text(json.dumps(dict(date=day(),targets=results),indent=2)+"\n")
    if not results:a.output.write_text(json.dumps(dict(date=day(),targets=[])))
    print(f"Alternate lookup: {len(results)} targets; {sum(bool(r['urls']) for r in results)} with source URLs (unverified)")

if __name__=="__main__":main()
