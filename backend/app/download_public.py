"""Download public corrosion UT datasets used for maturity level 5 validation.

Sources (CC-BY-4.0):
  - Zenodo 13897090 — coastal S355 uniform corrosion UT (primary)
  - Zenodo 22673386 — WILLOW HarshLab pre-pitted backwall TOF (external)

Usage:
  python -m app.download_public
"""
from __future__ import annotations

import hashlib
import json
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import config

PUBLIC = config.DATA_DIR / "public"
MANIFEST_PATH = config.REPO / "results" / "data_manifest.json"

DATASETS = [
    {
        "id": "zenodo-13897090-uniform",
        "role": "primary",
        "doi": "10.5281/zenodo.13897090",
        "url": "https://zenodo.org/records/13897090/files/UniformCorrosionExperiment_Ceit.json?download=1",
        "filename": "UniformCorrosionExperiment_Ceit.json",
        "license": "CC-BY-4.0",
        "sha256": "87033b35f7964eb34265e6e4e5f0e1252b2214480b6f39871029811e3e3dbf1b",
    },
    {
        "id": "zenodo-22673386-v212",
        "role": "external",
        "doi": "10.5281/zenodo.22673386",
        "url": "https://zenodo.org/records/22673386/files/Harshlab_V212_2mm_0p7mm_pit_evolution.xlsx?download=1",
        "filename": "Harshlab_V212_2mm_0p7mm_pit_evolution.xlsx",
        "license": "CC-BY-4.0",
        "sha256": "cbe5356acca40a91a4e092936378c2cda77565dab2975b2b1af14c2384fe48b4",
    },
    {
        "id": "zenodo-22673386-v116",
        "role": "external",
        "doi": "10.5281/zenodo.22673386",
        "url": "https://zenodo.org/records/22673386/files/Harshlab_V116_1mm_0p5mm_pit_evolution.xlsx?download=1",
        "filename": "Harshlab_V116_1mm_0p5mm_pit_evolution.xlsx",
        "license": "CC-BY-4.0",
        "sha256": "3f61b44efa824a30d6edc791355bb52d6343e019a5f6647d62c7d382621baa3f",
    },
]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "corrosion-60ta-maturity5/1.0"})
    with urllib.request.urlopen(req, timeout=600) as resp, tmp.open("wb") as out:
        while True:
            block = resp.read(1 << 20)
            if not block:
                break
            out.write(block)
    tmp.replace(dest)


def ensure_datasets(force: bool = False) -> dict:
    """Download missing files, verify checksums, write manifest."""
    PUBLIC.mkdir(parents=True, exist_ok=True)
    (config.REPO / "results").mkdir(parents=True, exist_ok=True)
    entries = []
    for ds in DATASETS:
        path = PUBLIC / ds["filename"]
        if force or not path.exists():
            print(f"Downloading {ds['id']} …")
            _download(ds["url"], path)
        digest = _sha256(path)
        if digest != ds["sha256"]:
            raise RuntimeError(
                f"Checksum mismatch for {ds['filename']}: got {digest}, expected {ds['sha256']}"
            )
        entry = {
            **{k: ds[k] for k in ("id", "role", "doi", "url", "filename", "license", "sha256")},
            "path": str(path.relative_to(config.REPO)) if path.is_relative_to(config.REPO) else str(path),
            "bytes": path.stat().st_size,
            "downloaded_or_verified_utc": datetime.now(timezone.utc).isoformat(),
        }
        entries.append(entry)
        print(f"OK {ds['filename']} sha256={digest[:16]}… ({path.stat().st_size} bytes)")
    manifest = {
        "purpose": "maturity level 5 public-data evidence for corrosion-60ta remaining-life / inspection prioritization",
        "mutex_note": (
            "Uses CEIT ultrasonic thickness / backwall TOF series — not PHMSA incident tables "
            "(reserved for techinco-RBI / iran-yasa sibling claims)."
        ),
        "datasets": entries,
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main():
    ensure_datasets()


if __name__ == "__main__":
    main()
