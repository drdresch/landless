"""Append immutable region/job deltas on private main and replay them on a fresh checkout."""
import gzip
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path
from discover import PRIVATE,ROOT,read,save,today
from publish import git

def journal(folder, events):
    raw=json.dumps(events,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()
    name=hashlib.sha256(raw).hexdigest()+".json.gz"
    path=folder/name
    folder.mkdir(parents=True,exist_ok=True)
    path.write_bytes(gzip.compress(raw,mtime=0))
    return path

def restore(events):
    for name,payload in events.items():
        name=Path(name)
        if name.is_absolute() or ".." in name.parts:
            raise ValueError("invalid checkpoint path")
        path=PRIVATE/name
        current=read(path,{})
        if name.as_posix()=="sources.json":
            union={r["domain"]:r for r in [*payload,*current]}
            save(path,list(union.values()))
        elif name.parts[0]=="jobs":
            if current.get("done") or current.get("next",0)>payload.get("next",0):
                continue
            if (current.get("next",0)==payload.get("next",0) and not payload.get("done")
                    and current.get("updatedAt","")>payload.get("updatedAt","")):
                continue
            payload["results"]={**current.get("results",{}),**payload["results"]}
            save(path,payload)
        elif name.name.endswith("-inventory.json"):
            for domain,row in payload.items():
                old=current.get(domain)
                if old is None or row.get("updatedAt","")>old.get("updatedAt",""):
                    current[domain]=row
            save(path,current)
        elif name.name.endswith("-leads.json"):
            union={row["url"]:row for row in (current or [])}
            for row in payload:
                existing=union.get(row["url"])
                if existing:
                    for key in ("lanes","regions"):
                        existing[key]=list(dict.fromkeys(existing.get(key,[])+row.get(key,[])))
                else:
                    union[row["url"]]=row
            save(path,list(union.values()))
        elif name.name.endswith("-coverage.json"):
            # Coverage receipts are reports, not live catalog state. Keep the
            # latest receipt across same-day reruns (or an old one if undated).
            if not current or payload.get("generatedAt","")>current.get("generatedAt",""):
                save(path,payload)
        elif name.name.endswith("-checks.json"):
            checks=current.setdefault("checks",{})
            for key,row in payload["checks"].items():
                if key not in checks or checks[key]["status"]=="unverified" or row["status"]!="unverified":
                    checks[key]=row
            current.update(date=payload["date"],elapsedSeconds=max(current.get("elapsedSeconds",0),payload["elapsedSeconds"]))
            save(path,current)

def restore_all(scope="*"):
    for p in sorted((PRIVATE/"journal").glob("*/"+scope+"/*.gz")):
        restore(json.loads(gzip.decompress(p.read_bytes())))

def push(path):
    relative=path.relative_to(ROOT)
    for attempt in range(4):
        git(ROOT,"fetch","origin","main")
        with tempfile.TemporaryDirectory() as folder:
            tree=Path(folder)/"work"
            git(ROOT,"worktree","add","--detach",str(tree),"origin/main")
            try:
                dest=tree/relative
                if dest.exists():return
                dest.parent.mkdir(parents=True,exist_ok=True)
                dest.write_bytes(path.read_bytes())
                git(tree,"add","--",str(relative))
                git(tree,"commit","-m","Save private Landless discovery batch [skip netlify]")
                try:
                    git(tree,"push","origin","HEAD:main")
                    return
                except subprocess.CalledProcessError:
                    if attempt==3:raise
            finally:
                git(ROOT,"worktree","remove","--force",str(tree))

class Checkpoints:
    def __init__(self,scope,upload):
        self.scope=scope
        self.upload=upload
        self.events={}
        self.errors=[]
    def add(self,path,payload):
        key=str(path.relative_to(PRIVATE))
        if key in self.events and "checks" in payload:
            payload=dict(payload,checks={**self.events[key]["checks"],**payload["checks"]})
        if key in self.events and path.name.endswith("-inventory.json"):
            payload={**self.events[key],**payload}
        self.events[key]=payload
    def flush(self):
        if self.events:
            path=journal(PRIVATE/"journal"/str(today())/self.scope,self.events)
            self.events={}
            if self.upload:
                try:push(path)
                except (OSError,subprocess.CalledProcessError) as exc:
                    self.errors.append(f"{path}: {exc}")
