"""Package public files and refresh the offline catalog while excluding private research."""
import json
from pathlib import Path
import shutil
from discover import ROOT

dest = ROOT / "dist"
dest.mkdir(exist_ok=True)
for item in ROOT.iterdir():
    if item.name.startswith(".") or item.name in {"dist","scripts","research","tests","archived-listings.json","netlify.toml","README.md"} or item.suffix in {".tmp",".py"}:
        continue
    if item.is_dir():
        shutil.copytree(item,dest/item.name,dirs_exist_ok=True)
    else:
        shutil.copy2(item,dest/item.name)
legacy=ROOT/"research/source-coverage"
if legacy.is_dir():
    shutil.copytree(legacy,dest/"research/source-coverage",dirs_exist_ok=True)
catalog=json.loads((ROOT/"listings.json").read_text())
page=(ROOT/"index.html").read_text()
start=page.index("let SEED=")+len("let SEED=")
end=page.index(";\nconst MAX=",start)
seed=json.dumps(catalog,ensure_ascii=False,separators=(",",":")).replace("<","\\u003c")
(dest/"index.html").write_text(page[:start]+seed+page[end:])
