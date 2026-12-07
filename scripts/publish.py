"""Apply reviewed decisions and fast-forward main. Replay on fresh main after a race."""
import argparse
import hashlib
import json
import subprocess
import tempfile
import time
from pathlib import Path

from catalog import apply
from verify import verify
from discover import PRIVATE, ROOT, is_excluded_island_apartment, read, save, today


def git(folder,*args):
    return subprocess.run(["git","-C",str(folder),*args],check=True,capture_output=True,text=True).stdout.strip()


def update_watchlist(watch, observations, day):
    by_url={r["url"]:r for r in watch}
    for obs in observations:
        w=obs.get("watch")
        if not w or is_excluded_island_apartment(w):
            continue
        if not obs.get("evidence") or not obs.get("source","").startswith("https://") or w["askingUSD"]<=250000:
            raise ValueError("invalid above-budget observation")
        prev=by_url.get(w["url"],{})
        history=list(prev.get("history",[]))
        if not history or history[-1]["askingUSD"]!=w["askingUSD"]:
            history.append({"date":str(day),"askingUSD":w["askingUSD"],"source":obs["source"]})
        by_url[w["url"]]=dict(w,history=history,lastChecked=str(day))
    return list(by_url.values())


def publish(path):
    observations=read(path)
    day=today()
    for attempt in range(3):
        git(ROOT,"fetch","origin","main")
        with tempfile.TemporaryDirectory() as temp:
            checkout=Path(temp)/"publish"
            git(ROOT,"worktree","add","--detach",str(checkout),"origin/main")
            try:
                c=checkout/"listings.json"
                a=checkout/"archived-listings.json"
                w=checkout/"research/pipeline/watchlist.json"
                old=read(c)
                archived=read(a,[])
                next_catalog,next_archive,report=apply(old,archived,[],day)
                watch=read(w,[])
                next_watch=watch
                report["needsReview"]=[]
                for obs in observations:
                    try:
                        candidate_watch=update_watchlist(next_watch,[obs],day)
                        rows,history,change=apply(next_catalog,next_archive,[obs],day)
                    except (ValueError,KeyError,TypeError) as exc:
                        report["needsReview"].append({"id":obs.get("id"),"error":str(exc)})
                        continue
                    next_watch,next_catalog,next_archive=candidate_watch,rows,history
                    for key,ids in change.items():
                        report.setdefault(key,[]).extend(ids)
                if old!=next_catalog:save(c,next_catalog)
                if archived!=next_archive:save(a,next_archive)
                if watch!=next_watch:save(w,next_watch)
                log=checkout/"research/pipeline"/path.name
                if log.exists() and read(log)!=observations:
                    digest=hashlib.sha256(json.dumps(observations,sort_keys=True).encode()).hexdigest()[:16]
                    log=log.with_name(log.stem+"-"+digest+".json")
                if read(log,[])!=observations:save(log,observations)
                if not git(checkout,"status","--porcelain"):
                    report["live"]=verify(c.read_bytes())
                    return report
                git(checkout,"add","--all")
                suffix=" [skip netlify]" if old==next_catalog else ""
                git(checkout,"commit","-m",f"Apply reviewed Landless findings for {day}{suffix}")
                try:
                    git(checkout,"push","origin","HEAD:main")
                    expected_commit=git(checkout,"rev-parse","HEAD") if old!=next_catalog else None
                    try:
                        report["live"]=verify(c.read_bytes(),expected_commit)
                    except RuntimeError:
                        if not expected_commit or attempt==2:
                            raise
                        git(checkout,"fetch","origin","main")
                        if git(checkout,"rev-parse","origin/main")!=expected_commit:
                            continue
                        git(checkout,"commit","--allow-empty","-m","Retry production catalog deployment")
                        git(checkout,"push","origin","HEAD:main")
                        report["live"]=verify(c.read_bytes(),git(checkout,"rev-parse","HEAD"))
                    return report
                except subprocess.CalledProcessError:
                    if attempt==2:raise
            finally:
                git(ROOT,"worktree","remove","--force",str(checkout))
        time.sleep(2**attempt)
    raise RuntimeError("publication failed")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observations",type=Path)
    print(json.dumps(publish(parser.parse_args().observations)))
