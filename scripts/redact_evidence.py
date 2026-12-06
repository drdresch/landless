"""Remove unneeded third-party map tokens from historical private evidence."""
import json
import tempfile
from pathlib import Path
from discover import ROOT, read, save
from evidence import redact
from publish import git


def clean():
    for attempt in range(4):
        git(ROOT,'fetch','origin','main')
        with tempfile.TemporaryDirectory() as temp:
            checkout=Path(temp)/'sanitize'
            git(ROOT,'worktree','add','--detach',str(checkout),'origin/main')
            try:
                changed=[]
                for path in (checkout/'research/pipeline/evidence').glob('*/*/*.json'):
                    original=read(path)
                    redacted=redact(original)
                    if original!=redacted:
                        save(path,redacted)
                        changed.append(str(path.relative_to(checkout)))
                if not changed:
                    print('No embedded map tokens remain')
                    return
                git(checkout,'add','research/pipeline/evidence')
                git(checkout,'commit','-m','Redact third-party map keys from private source evidence')
                try:
                    git(checkout,'push','origin','HEAD:main')
                    print(json.dumps(dict(redactedFiles=len(changed))))
                    return
                except Exception:
                    if attempt==3:raise
            finally:git(ROOT,'worktree','remove','--force',str(checkout))


if __name__=='__main__':clean()
