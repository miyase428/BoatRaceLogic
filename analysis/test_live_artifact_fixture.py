#!/usr/bin/env python3
"""Read-only, race-free fixture snapshots for LIVE artifact identity tests."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path

SOURCE_ENV = "BOATRACE_TEST_ARTIFACT_SOURCE"
TRIPLET_NAMES = {
    "ledger": "course4_attack_history_canonical_ledger_v1.csv",
    "ledger_manifest": "course4_attack_history_canonical_ledger_v1_manifest.json",
    "ledger_state": "course4_attack_history_canonical_ledger_v1_live_state.json",
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def source_root() -> Path:
    raw = os.environ.get(SOURCE_ENV, "")
    if not raw:
        raise RuntimeError(f"{SOURCE_ENV} must explicitly name a read-only artifact directory")
    root = Path(raw)
    if not root.is_absolute() or not root.is_dir():
        raise RuntimeError(f"{SOURCE_ENV} must be an existing absolute directory")
    return root.resolve()


def _regular_file(path: Path) -> None:
    if path.is_symlink() or not path.is_file():
        raise RuntimeError(f"fixture source must be a regular non-symlink file: {path.name}")


def snapshot_files(destination: Path, names: list[str] | tuple[str, ...], *, root: Path | None = None) -> dict[str, Path]:
    """Copy one stable generation and reject concurrent source mutation."""
    root = source_root() if root is None else Path(root).resolve()
    destination = Path(destination)
    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    sources = {name: root / name for name in names}
    for source in sources.values():
        _regular_file(source)
    before = {name: sha256(path) for name, path in sources.items()}
    copied: dict[str, Path] = {}
    for name, source in sources.items():
        target = destination / name
        with source.open("rb") as src, target.open("xb") as dst:
            shutil.copyfileobj(src, dst, length=1024 * 1024)
        target.chmod(0o600)
        copied[name] = target
    after = {name: sha256(path) for name, path in sources.items()}
    copied_hashes = {name: sha256(path) for name, path in copied.items()}
    if before != after or before != copied_hashes:
        raise RuntimeError("artifact source changed while fixture snapshot was copied")
    return copied


def validate_live_triplet(paths: dict[str, Path]) -> dict[str, str]:
    ledger = paths[TRIPLET_NAMES["ledger"]]
    manifest_path = paths[TRIPLET_NAMES["ledger_manifest"]]
    state_path = paths[TRIPLET_NAMES["ledger_state"]]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    state = json.loads(state_path.read_text(encoding="utf-8"))
    identities = {
        "ledger": sha256(ledger),
        "ledger_manifest": sha256(manifest_path),
        "ledger_state": sha256(state_path),
    }
    checks = (
        manifest.get("ledger_version") == "v1",
        manifest.get("ledger_sha256") == identities["ledger"],
        state.get("ledger_version") == "v1",
        state.get("ledger_sha256") == identities["ledger"],
        state.get("manifest_sha256") == identities["ledger_manifest"],
        state.get("baseline_source_sha256") == manifest.get("baseline_source_sha256"),
    )
    if not all(checks):
        raise RuntimeError("LIVE ledger/manifest/live_state generation is inconsistent")
    return identities


def snapshot_live_fixture(destination: Path, extra_names: list[str] | tuple[str, ...]) -> tuple[dict[str, Path], dict[str, str]]:
    names = tuple(dict.fromkeys((*TRIPLET_NAMES.values(), *extra_names)))
    paths = snapshot_files(destination, names)
    return paths, validate_live_triplet(paths)


def clone_fixture(paths: dict[str, Path], destination: Path) -> dict[str, Path]:
    destination = Path(destination)
    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    copied = {}
    for name, source in paths.items():
        target = destination / name
        with source.open("rb") as src, target.open("xb") as dst:
            shutil.copyfileobj(src, dst, length=1024 * 1024)
        target.chmod(0o600)
        if sha256(source) != sha256(target):
            raise RuntimeError(f"fixture clone hash mismatch: {name}")
        copied[name] = target
    return copied
