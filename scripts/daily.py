"""Run one existing Landless search, persist progress, publish reviewed data and verify production."""
import argparse
import concurrent.futures
import json
import tempfile
from pathlib import Path
from checkpoint import restore_all
from discover import ROOT,REGIONS,PRIVATE,read,run,save,today
from publish import publish,update_watchlist
from verify import verify
from catalog import apply
from sources import run as inventories

def daily(args):
    connector=getattr(args,"connector",False)
    if connector:
        args.sync=False
    if connector or args.sync:
        restore_all(args.scope)
    errors=[]
    # The two inputs are independent. One failed provider must not discard the other.
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(inventories,args.scope,args.workers,args.sync) if not args.region and not args.category else None
        try:
            run(args)
        except Exception as exc:
            errors.append("regional discovery: "+str(exc))
        if future:
            try:
                leads=future.result()
                with tempfile.TemporaryDirectory() as temp:
                    path=Path(temp)/"inventory.json"
                    save(path,leads)
                    run(argparse.Namespace(**{**vars(args),"leads":path}))
            except Exception as exc:
                errors.append("inventory: "+str(exc))
    results=[]
    # Reviewed batches can also be applied with publish.py as soon as they are ready.
    for p in args.review or [PRIVATE/(str(today())+"-"+args.scope+"-expiry.json")]:
        if not args.review and not p.exists():save(p,[])
        try:
            if connector:
                current=read(ROOT/"listings.json")
                archive=read(ROOT/"archived-listings.json",[])
                watch=read(PRIVATE/"watchlist.json",[])
                observations=read(p)
                rows,history,result=apply(current,archive,observations,today())
                watched=update_watchlist(watch,observations,today())
                if rows!=current or history!=archive or watch!=watched:
                    errors.append("Connector publication required for "+str(p))
                    continue
                result["needsReview"]=[]
                result["live"]=verify((ROOT/"listings.json").read_bytes())
            else:
                result=publish(p)
            results.append(result)
            if result["needsReview"]:
                errors.append("Unresolved observations in "+p.name)
        except Exception as exc:
            errors.append("publication: "+str(exc))
    print(json.dumps({"scope":args.scope,"published":results,"errors":errors}))
    if errors:raise SystemExit(1)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--scope",choices=["all","resorts"],required=True)
    p.add_argument("--region",choices=REGIONS)
    p.add_argument("--category")
    p.add_argument("--review",type=Path,action="append")
    p.add_argument("--workers",type=int,default=6)
    p.add_argument("--cache",type=Path)
    p.add_argument("--leads",type=Path)
    p.add_argument("--connector",action="store_true",help="Use connector-supplied main and verify reviewed batches after fast-forward publication")
    p.add_argument("--sync",action=argparse.BooleanOptionalAction,default=True)
    daily(p.parse_args())
