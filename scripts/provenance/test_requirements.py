"""Guard: every third-party package the tracked Python code imports is named in requirements.txt and pinned in requirements-lock.txt."""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# import name -> distribution name, where they differ
DIST_OF = {"sklearn": "scikit-learn", "paho": "paho-mqtt", "psycopg2": "psycopg2-binary"}
# imported only by one optional script (see the comment in requirements.txt)
# ai_scada_steam is built locally from rust/steam; without it the simulator uses the Python path
OPTIONAL = {"torch", "ai_scada_steam"}
# imported, but supplied by a declared package (fastapi brings starlette)
SUPPLIED = {"starlette"}


def canon(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def declared(path: Path) -> set:
    names = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if line:
            names.add(canon(re.split(r"[<>=!~\[ ;]", line, maxsplit=1)[0]))
    return names


def third_party_imports() -> dict:
    tracked = subprocess.run(["git", "ls-files", "*.py"], cwd=PROJECT_ROOT, capture_output=True, text=True, check=True).stdout.split("\n")
    # a top-level name that is a folder or module of the repository, or a sibling file in the same folder, is local
    local = {p.name for p in PROJECT_ROOT.iterdir() if p.is_dir()} | {p.stem for p in PROJECT_ROOT.glob("*.py")}
    local |= {Path(f).stem for f in tracked if f}
    found: dict = {}
    for rel in tracked:
        if not rel or rel.startswith("frontend/"):
            continue
        for node in ast.walk(ast.parse((PROJECT_ROOT / rel).read_bytes())):
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module.split(".")[0]]
            else:
                continue
            for name in names:
                if name not in sys.stdlib_module_names and name not in local:
                    found.setdefault(name, rel)
    return found


def test_every_third_party_import_is_declared():
    names = declared(PROJECT_ROOT / "requirements.txt")
    missing = {imp: rel for imp, rel in third_party_imports().items()
               if imp not in OPTIONAL | SUPPLIED and canon(DIST_OF.get(imp, imp)) not in names}
    assert not missing, f"imported but not in requirements.txt: {missing}"


def test_every_declared_package_is_pinned_in_the_lock_file():
    lock = declared(PROJECT_ROOT / "requirements-lock.txt")
    assert declared(PROJECT_ROOT / "requirements.txt") <= lock
    for line in (PROJECT_ROOT / "requirements-lock.txt").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            assert re.fullmatch(r"[A-Za-z0-9_.\-]+==[0-9][A-Za-z0-9_.+!\-]*", line), line
