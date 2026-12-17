"""Collect a resumable private search receipt and a separate queue for evidence review.

No publishing, catalog edits, automatic decisions or credentials. Its exit status
is deliberately nonzero unless the configured coverage was demonstrably complete.
"""
import argparse
import concurrent.futures
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

from checkpoint import Checkpoints, restore_all
from discover import PRIVATE, ROOT, is_maine_lead, is_excluded_island_apartment, read, save, today
from regions import discover, focused_plan, plan
from fair_queue import REGION_ORDER, round_robin
from search_coverage import summarize
from reach_discovery import read_candidates
from sources import configured_sources, run as inventories


def url_key(url):
    p=urlsplit(url)
    kept=[(k,v) for k,v in parse_qsl(p.query,keep_blank_values=True)
          if not (k.lower().startswith("utm_") or k.lower() in {"fbclid","gclid"})]
    return urlunsplit(("https",p.netloc.lower().removeprefix("www."),
                       p.path.rstrip("/") or "/",urlencode(sorted(kept)),""))


def collect(scope, seconds=240, workers=6, sync=False, max_pages=4, deep=False, reach=None):
    day=today()
    planner=plan if deep else focused_plan
    profile="deep" if deep else "daily"
    job_scope=f"{scope}-{profile}"
    deadline=time.monotonic()+seconds
    restore_all(scope)
    journal=Checkpoints(scope,sync)
    configured=configured_sources(scope)
    path=PRIVATE/f"{day}-{scope}-leads.json"
    report_path=PRIVATE/f"{day}-{scope}-{profile}-coverage.json"
    review_path=PRIVATE/f"{day}-{scope}-review-queue.json"
    known={url_key(row["url"]) for name in ("listings.json","archived-listings.json")
           for row in read(ROOT/name,[]) if row.get("url")}
    # A crash after a source finishes can be recovered from its own checkpoint.
    queue={url_key(row["url"]):row for row in read(path,[])
           if not (is_maine_lead(row) or is_excluded_island_apartment(row))}
    last_save=time.monotonic()
    faults=[]

    def ingest(row, lane):
        if is_maine_lead(row) or is_excluded_island_apartment(row):
            return
        key=url_key(row["url"])
        entry=queue.setdefault(key,dict(row,lanes=[],regions=[]))
        if lane not in entry["lanes"]:
            entry["lanes"].append(lane)
        if row.get("leadTags"):
            entry["leadTags"]=list(dict.fromkeys(entry.get("leadTags",[])+row["leadTags"]))
        if row.get("region") and row["region"] not in entry["regions"]:
            entry["regions"].append(row["region"])

    def persist():
        save(path,list(queue.values()))
        journal.add(path,list(queue.values()))
        journal.flush()
        return time.monotonic()

    reach_summary={"status":"not configured"}
    if reach is not None:
        try:
            report=read(reach,{})
            if not isinstance(report,dict) or not isinstance(report.get("attempts"),list) or not isinstance(report.get("leads"),list) or report.get("date")!=str(day):
                raise ValueError("missing or invalid Reach receipt")
            rows=read_candidates(report,day)
            for row in rows:
                ingest(row,"agent-reach")
            reach_summary={"status":"searched" if any(isinstance(a,dict) and a.get("status")=="searched" for a in report["attempts"]) else "unavailable",
                           "attempts":len(report.get("attempts",[])),
                           "privateLeads":len(report.get("leads",[])),
                           "candidateLeads":len(rows),"complete":bool(report.get("complete"))}
            # The report is saved privately, and is not used for publication.
            if report.get("date")==str(day):
                reach_path=PRIVATE/f"{day}-{scope}-reach-coverage.json"
                save(reach_path,report)
                journal.add(reach_path,report)
            persist()
        except (OSError,ValueError,TypeError,KeyError) as exc:
            reach_summary={"status":"unavailable","error":type(exc).__name__}
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        direct=pool.submit(inventories,scope,workers,sync,deadline)
        try:
            for row in discover(scope,workers=workers,checkpoint=journal.add,
                                deadline=deadline,page_limit=max_pages,priority=True,
                                planner=planner,job_scope=job_scope):
                ingest(row,"regional search")
                if time.monotonic()-last_save>=20:
                    last_save=persist()
        except Exception as exc:
            faults.append("regional search: "+str(exc))
        try:
            direct.result()
        except Exception as exc:
            faults.append("source inventory: "+str(exc))
        # Recover completed sources even when a different source or upload failed.
        for domain,record in read(PRIVATE/f"{day}-{scope}-inventory.json",{}).items():
            if domain in configured:
                for row in record["results"]:
                    ingest(row,domain)
    persist()
    # Older known listings still go through the separate catalog audit. Cross-site
    # duplicates and original publication dates still need evidence review.
    pending=[row for key,row in queue.items() if key not in known]
    pending.sort(key=lambda row:(-len(row["lanes"]),row["url"]))
    pending = list(round_robin(pending, lambda row: row.get("region", "US"), REGION_ORDER))
    save(review_path,pending)
    journal.add(review_path,pending)
    receipt=summarize(PRIVATE,day,scope,configured,planner,job_scope)
    receipt.update(profile=profile,rawLeadCount=len(queue), reviewQueueCount=len(pending), searchErrors=[*faults,*journal.errors],
                   requestedSeconds=seconds, maxQueryPages=max_pages, reviewQueue=review_path.name,
                   agentReach=reach_summary)
    if faults or journal.errors:
        receipt["coverageComplete"]=False
    save(report_path,receipt)
    journal.add(report_path,receipt)
    journal.flush()
    if journal.errors:
        receipt["coverageComplete"]=False
        receipt["searchErrors"]=list(dict.fromkeys([*receipt["searchErrors"],*journal.errors]))
        save(report_path,receipt)
    return receipt


if __name__=="__main__":
    import json
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--scope",choices=("all","resorts"),required=True)
    cli.add_argument("--seconds",type=int,default=240)
    cli.add_argument("--workers",type=int,default=6)
    cli.add_argument("--max-pages",type=int,default=4)
    cli.add_argument("--sync",action="store_true")
    cli.add_argument("--reach",type=Path,help="Private Agent Reach search receipt")
    cli.add_argument("--deep",action="store_true",help="Use the expanded regional matrix")
    cli.add_argument("--plan",action="store_true",help="Print named sources and all queries without network access")
    args=cli.parse_args()
    if not (1<=args.workers<=12 and 1<=args.max_pages<=12 and args.seconds>=1):
        cli.error("workers and max-pages must be within 1–12, seconds positive")
    if args.plan:
        print(json.dumps({"sources":configured_sources(args.scope),
                          "queries":list(dict.fromkeys((plan if args.deep else focused_plan)(today(),args.scope)))},ensure_ascii=False))
    else:
        receipt=collect(args.scope,args.seconds,args.workers,args.sync,args.max_pages,args.deep,args.reach)
        print(json.dumps({key:receipt[key] for key in ("date","scope","coverageComplete","counts",
                                                        "rawLeadCount","reviewQueueCount","searchErrors")}))
        raise SystemExit(0 if receipt["coverageComplete"] else 2)

