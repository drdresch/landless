"""Audit current catalog pages and photos without inferring property decisions."""
import concurrent.futures
import json
import os
from checkpoint import Checkpoints, push, restore_all
from discover import ROOT, PRIVATE, read, save, today, inspect
from verify import verify
from publish import git

def audit():
    restore_all("all")
    git(ROOT,"fetch","origin","main")
    expected=git(ROOT,"show","origin/main:listings.json").encode()+b"\n"
    current=json.loads(expected)
    tasks=[dict(kind=kind,id=r["id"],url=r.get(field,""))
           for r in current for kind,field in
           (("listing","url"),("photo","image"))]
    def check(task):
        try:
            return dict(task,**inspect(task))
        except Exception as exc:
            return dict(task,status="unverified",error=str(exc))
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        checks=list(pool.map(check,tasks))
    report=dict(date=str(today()),scope="all",checks=checks,
                automaticDecisions=False,live=verify(expected))
    path=PRIVATE/f"{today()}-all-hosted-audit.json"
    save(path,report)
    journal=Checkpoints("all",True)
    journal.add(path,report)
    journal.flush()
    if journal.errors:
        raise RuntimeError("; ".join(journal.errors))
    # Immutable, readable receipt for connector-only evidence review.
    run_id=os.environ.get("GITHUB_RUN_ID","manual")
    attempt=os.environ.get("GITHUB_RUN_ATTEMPT","1")
    from collect import url_key
    known={url_key(r["url"]) for name in ("listings.json","archived-listings.json")
           for r in read(ROOT/name,[]) if r.get("url")}
    queue=read(PRIVATE/f"{today()}-all-review-queue.json",None)
    if queue is None:
        queue=[r for r in read(PRIVATE/f"{today()}-all-leads.json",[])
               if url_key(r["url"]) not in known]
    profile=os.environ.get("LANDLESS_SEARCH_PROFILE","daily")
    receipt=dict(report,coverage=read(PRIVATE/f"{today()}-all-{profile}-coverage.json",{}),
                 reviewQueue=queue)
    durable=PRIVATE/f"{today()}-all-hosted-{run_id}-{attempt}.json"
    save(durable,receipt)
    push(durable)
    print(json.dumps(dict(live=report["live"],photosDecoded=sum(
        r["kind"]=="photo" and r["status"]=="decoded" for r in checks),
        checks=len(checks),unverified=sum(r["status"]=="unverified" for r in checks))))
if __name__=="__main__":
    audit()

