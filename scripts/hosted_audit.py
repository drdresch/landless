"""Audit current catalog pages and photos without inferring property decisions."""
import concurrent.futures
import json
from checkpoint import Checkpoints
from discover import ROOT, PRIVATE, read, save, today, inspect
from verify import verify

def audit():
    tasks=[dict(kind=kind,id=r["id"],url=r.get(field,""))
           for r in read(ROOT/"listings.json") for kind,field in
           (("listing","url"),("photo","image"))]
    def check(task):
        try:
            return dict(task,**inspect(task))
        except Exception as exc:
            return dict(task,status="unverified",error=str(exc))
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        checks=list(pool.map(check,tasks))
    report=dict(date=str(today()),scope="all",checks=checks,
                automaticDecisions=False,live=verify((ROOT/"listings.json").read_bytes()))
    path=PRIVATE/f"{today()}-all-hosted-audit.json"
    save(path,report)
    journal=Checkpoints("all",True)
    journal.add(path,report)
    journal.flush()
    if journal.errors:
        raise RuntimeError("; ".join(journal.errors))
    print(json.dumps(dict(live=report["live"],photosDecoded=sum(
        r["kind"]=="photo" and r["status"]=="decoded" for r in checks),
        checks=len(checks),unverified=sum(r["status"]=="unverified" for r in checks))))
if __name__=="__main__":
    audit()
