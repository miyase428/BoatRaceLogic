#!/usr/bin/env python3
"""Read-only migration observations, never an activation token or substitute for fencing writers."""
import argparse
import fcntl
import json
import os
from pathlib import Path
from dashboard_runtime import assert_clear
from dashboard_files import private_directory, secure_read


def observe(legacy, runtime):
    legacy, runtime = Path(legacy), Path(runtime)
    private_directory(runtime)
    if legacy.is_symlink() or not legacy.is_dir():
        raise ValueError("Invalid legacy root")
    issues, held = [], []
    old = legacy / "output/sync-trial"
    if old.is_symlink() or not old.is_dir():
        raise ValueError("Missing legacy audit directory")
    for path in old.rglob("*"):
        if path.is_symlink():
            issues.append("legacy_symlink")
        elif path.is_file() and (path.name.startswith(("commit-pending-", "attempt-", ".incomplete-"))):
            issues.append("legacy_unresolved_record")
    try:
        assert_clear({"state":runtime / "state"})
    except (OSError, ValueError, RuntimeError, KeyError, TypeError):
        issues.append("new_unresolved_or_invalid_state")
    for path in [old/"dashboard-sync.lock",old/"dashboard-sync-range.lock",old/"daily-state/daily.lock"]:
        if not path.is_file() or path.is_symlink():
            issues.append("legacy_lock_missing_or_unsafe")
            continue
        before=path.stat()
        with path.open("rb") as handle:
            try:
                fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
                after=path.stat();fd=os.fstat(handle.fileno())
                if (before.st_dev,before.st_ino)!=(fd.st_dev,fd.st_ino) or (after.st_dev,after.st_ino)!=(fd.st_dev,fd.st_ino):
                    issues.append("legacy_lock_identity_changed")
            except BlockingIOError:
                held.append(path.name);issues.append("legacy_writer_lock_held")
            finally:
                fcntl.flock(handle,fcntl.LOCK_UN)
    registry=runtime/"locks/.lock-identities.json"
    if registry.exists():
        try:
            entries=json.loads(secure_read(registry,private=True))
            if not isinstance(entries,dict):raise ValueError("Invalid registry")
            for kind,identity in entries.items():
                if kind not in ("single","range","daily"):raise ValueError("Invalid kind")
                path=runtime/"locks"/kind;private_directory(path);st=path.stat()
                if identity!=[st.st_dev,st.st_ino]:raise ValueError("Changed lock")
                fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
                try:
                    fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                finally:os.close(fd)
        except (OSError,ValueError,TypeError):issues.append("new_lock_busy_or_invalid")
    elif any((runtime/"locks"/kind).exists() for kind in ("single","range","daily")):
        issues.append("new_unregistered_lock")
    return {"observation":"blocked" if issues else "clear_at_observation", "issues":sorted(set(issues)),
            "held_legacy_locks":held,"safe_to_activate":False,
            "requires":"independent approval and fencing of ALL legacy/new writer entrypoints; observation is not atomic activation", 
            "legacy_success_imported":False,"state_migrated":False}


def main():
    parser=argparse.ArgumentParser();parser.add_argument("--legacy-root",required=True);parser.add_argument("--runtime-root",required=True)
    a=parser.parse_args()
    try:
        report=observe(a.legacy_root,a.runtime_root);print(json.dumps(report));return 2 if report["issues"] else 0
    except (OSError,ValueError,RuntimeError) as exc:
        print(json.dumps({"observation":"blocked","reason":type(exc).__name__,"safe_to_activate":False}));return 2

if __name__=="__main__":raise SystemExit(main())
