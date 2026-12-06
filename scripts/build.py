"""Build the public catalog from an explicit allowlist."""
import hashlib
import json
import os
from pathlib import Path
import shutil
from discover import ROOT, is_maine_state

data = (ROOT / "listings.json").read_bytes()
catalog = json.loads(data)
if any(is_maine_state(row.get("state")) for row in catalog):
    raise ValueError("Maine is outside the listing area")
dest = ROOT / "dist"
if dest.exists():
    shutil.rmtree(dest)
dest.mkdir()
(dest / "listings.json").write_bytes(data)
page = (ROOT / "index.html").read_text()
start = page.index("let SEED=") + len("let SEED=")
end = page.index(";\nconst MAX=", start)
seed = json.dumps(catalog, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
(dest / "index.html").write_text(page[:start] + seed + page[end:])
(dest / "release.json").write_text(json.dumps({
    "commit": os.getenv("COMMIT_REF"), "deploy": os.getenv("DEPLOY_ID"),
    "catalogSHA256": hashlib.sha256(data).hexdigest()
}))
