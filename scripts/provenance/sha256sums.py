"""Write or check ``SHA256SUMS`` for the raw data files tracked in git.

    python -m scripts.provenance.sha256sums --write   # (re)create SHA256SUMS
    python -m scripts.provenance.sha256sums --check   # exit 1 on any difference

The file uses the ``sha256sum`` text format (``<hash>  <path>``, forward
slashes), so ``sha256sum -c SHA256SUMS`` works too. ``--check`` reports changed,
missing and unexpected files; it never modifies anything.
"""

from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SUMS_NAME = "SHA256SUMS"
TRACKED_PREFIX = "data/raw/"


def sha256_file(path: Path, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(chunk_size), b""):
            digest.update(block)
    return digest.hexdigest()


def tracked_raw_files(root: Path = PROJECT_ROOT) -> List[str]:
    """Git-tracked files under data/raw, as sorted forward-slash paths."""
    done = subprocess.run(
        ["git", "ls-files", "-z", "--", TRACKED_PREFIX],
        cwd=root, capture_output=True, check=True,
    )
    names = [n.decode("utf-8") for n in done.stdout.split(b"\0") if n]
    return sorted(names)


def compute_sums(root: Path, files: Iterable[str]) -> Dict[str, str]:
    return {name: sha256_file(root / name) for name in files}


def format_sums(sums: Dict[str, str]) -> str:
    return "".join(f"{sums[name]}  {name}\n" for name in sorted(sums))


def parse_sums(text: str) -> Dict[str, str]:
    sums: Dict[str, str] = {}
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        digest, sep, name = line.partition("  ")
        if not sep or len(digest) != 64 or not name:
            raise ValueError(f"line {number} is not '<sha256>  <path>': {line!r}")
        if name in sums:
            raise ValueError(f"line {number}: {name!r} listed twice")
        sums[name] = digest.lower()
    return sums


def check_sums(
    root: Path, expected: Dict[str, str], actual_files: Optional[Iterable[str]] = None
) -> List[str]:
    """Problems found; an empty list means every file matches."""
    problems: List[str] = []
    for name in sorted(expected):
        path = root / name
        if not path.is_file():
            problems.append(f"MISSING   {name}")
        elif sha256_file(path) != expected[name]:
            problems.append(f"CHANGED   {name}")
    if actual_files is not None:
        for name in sorted(set(actual_files) - set(expected)):
            problems.append(f"UNLISTED  {name} (tracked in git, not in {SUMS_NAME})")
    return problems


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true")
    group.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)

    sums_path = PROJECT_ROOT / SUMS_NAME
    files = tracked_raw_files()
    if args.write:
        sums_path.write_text(
            format_sums(compute_sums(PROJECT_ROOT, files)), encoding="utf-8", newline="\n"
        )
        print(f"wrote {SUMS_NAME}: {len(files)} files")
        return 0

    if not sums_path.is_file():
        print(f"{SUMS_NAME} not found; run with --write first")
        return 1
    problems = check_sums(
        PROJECT_ROOT, parse_sums(sums_path.read_text(encoding="utf-8")), files
    )
    for line in problems:
        print(line)
    print(f"{len(files)} tracked files checked, {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
