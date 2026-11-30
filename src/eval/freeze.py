"""eval/freeze.py — lock the development set and the held-out benchmark.

    python -m src.eval.freeze            # verify both datasets against the manifest
    python -m src.eval.freeze --write    # (re)create the manifest; refuses if one exists
                                         # unless --force is also given

The manifest (src/data/frozen_manifest.json) stores a SHA-256 for every file of
the two datasets: the 200 development FIRs and the 124 held-out FIRs, each with
its answer key. Hashes are taken after normalising line endings, so a Windows
checkout (CRLF) and a Linux one (LF) agree.

Anything that rewrites a frozen file (the held-out generator, a hand edit, a
stray `git checkout`) makes `verify()` fail, and the evaluation command
refuses to run. Enhanced synthetic data must go in a NEW directory, never here.

This file lives in eval/ because it opens the answer keys (Rule 1).
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

from src import settings

MANIFEST_NAME = "frozen_manifest.json"

# dataset name -> (FIR file, answer-key files, expected FIR count), relative to the data dir
DATASETS = {
    "development": ("firs.json",
                    ("answer_key/ground_truth.csv", "answer_key/gang_profiles.json"), 200),
    "heldout": ("heldout/firs.json",
                ("heldout/answer_key/ground_truth.csv", "heldout/answer_key/gang_profiles.json"), 124),
}


class FrozenDatasetError(RuntimeError):
    """Raised when something tries to overwrite a frozen dataset."""


def manifest_path(data_dir: Path | None = None) -> Path:
    return Path(data_dir or settings.data_dir()) / MANIFEST_NAME


def sha256_file(path: Path) -> str:
    data = Path(path).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def build_manifest(data_dir: Path | None = None) -> dict:
    root = Path(data_dir or settings.data_dir())
    out = {"note": "Frozen datasets. Do not edit. Put enhanced data in a new directory.",
           "hash": "sha256 of file content with CRLF normalised to LF", "datasets": {}}
    for name, (firs, keys, n) in DATASETS.items():
        records = json.loads((root / firs).read_text(encoding="utf-8"))
        files = {rel: sha256_file(root / rel) for rel in (firs, *keys)}
        out["datasets"][name] = {"n_firs": len(records), "files": files}
    return out


def is_frozen(data_dir: Path | None = None) -> bool:
    return manifest_path(data_dir).is_file()


def verify(data_dir: Path | None = None) -> list[str]:
    """Return a list of problems; an empty list means both datasets are intact."""
    root = Path(data_dir or settings.data_dir())
    mp = manifest_path(root)
    if not mp.is_file():
        return [f"no manifest at {mp}; run `python -m src.eval.freeze --write` once"]
    manifest = json.loads(mp.read_text(encoding="utf-8"))
    problems = []
    for name, (firs, keys, n) in DATASETS.items():
        entry = manifest.get("datasets", {}).get(name)
        if entry is None:
            problems.append(f"{name}: missing from manifest")
            continue
        for rel in (firs, *keys):
            p = root / rel
            if not p.is_file():
                problems.append(f"{name}: {rel} is missing")
            elif sha256_file(p) != entry["files"].get(rel):
                problems.append(f"{name}: {rel} has changed since it was frozen")
        if (root / firs).is_file():
            count = len(json.loads((root / firs).read_text(encoding="utf-8")))
            if count != n or entry.get("n_firs") != n:
                problems.append(f"{name}: expected {n} FIRs, found {count}")
    return problems


def guard_write(target: Path, data_dir: Path | None = None) -> None:
    """Called by generators before writing. Refuses to touch a frozen location."""
    root = Path(data_dir or settings.data_dir()).resolve()
    t = Path(target).resolve()
    frozen_roots = {root, root / "heldout"}
    if is_frozen(root) and t in frozen_roots:
        raise FrozenDatasetError(
            f"{t} holds a frozen dataset. Write enhanced data to a new directory instead "
            f"(or delete {MANIFEST_NAME} deliberately if you really mean to replace it)."
        )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true", help="create the manifest from the files on disk")
    ap.add_argument("--force", action="store_true", help="with --write: overwrite an existing manifest")
    a = ap.parse_args(argv)
    if a.write:
        if is_frozen() and not a.force:
            print(f"{manifest_path()} already exists. Datasets are frozen; use --force only on purpose.", file=sys.stderr)
            return 2
        m = build_manifest()
        manifest_path().write_text(json.dumps(m, indent=2) + "\n", encoding="utf-8")
        for name, e in m["datasets"].items():
            print(f"froze {name}: {e['n_firs']} FIRs, {len(e['files'])} files")
        return 0
    problems = verify()
    if problems:
        print("FROZEN DATASETS NOT INTACT:", *problems, sep="\n  ", file=sys.stderr)
        return 1
    print("frozen datasets intact: development (200 FIRs) and held-out (124 FIRs) match the manifest")
    return 0


if __name__ == "__main__":
    sys.exit(main())
