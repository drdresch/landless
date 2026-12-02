"""Verify the public Netlify deploy marker, exact catalog bytes, and calendar counts."""
import argparse
import datetime as dt
import hashlib
import json
import time
import urllib.request
from pathlib import Path
from discover import today

SITE = "https://landless.netlify.app"

def verify(expected, commit=None, site=SITE, timeout=240):
    deadline = time.monotonic()+timeout
    while True:
        try:
            def get(path):
                req=urllib.request.Request(site+"/"+path+"?verify="+str(time.time_ns()),headers={"Cache-Control":"no-cache"})
                with urllib.request.urlopen(req,timeout=12) as response:
                    return response.read()
            marker=json.loads(get("release.json"))
            data=get("listings.json")
            if commit and marker["commit"]!=commit:
                raise ValueError("production has a different commit")
            if data!=expected or marker["catalogSHA256"]!=hashlib.sha256(data).hexdigest():
                raise ValueError("deployed catalog differs from expected bytes")
            rows=json.loads(data)
            day=today()
            first=max(str(day-dt.timedelta(days=6)),"2026-11-21")
            return dict(marker,properties=len(rows),today=sum(r.get("added")==str(day) for r in rows),
                        week=sum(first<=r.get("added","")<=str(day) for r in rows))
        except (OSError,ValueError,KeyError) as exc:
            if time.monotonic()>=deadline:
                raise RuntimeError("production verification failed") from exc
            time.sleep(3)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("catalog",type=Path)
    p.add_argument("--commit")
    a=p.parse_args()
    print(json.dumps(verify(a.catalog.read_bytes(),a.commit)))
