"""Configuration wiring only. Import does not read configuration or open anything."""
from pathlib import Path
import sys
# CLI entrypoints live in this directory; the shared validator stays in analysis/.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dashboard_settings import load_settings, runtime_paths, _path
from dashboard_files import PinnedFile

def configure(path,expected_digest=None):
    checkout = Path(__file__).resolve().parents[2]
    d = load_settings(path, checkout_root=checkout, expected_digest=expected_digest)
    t = d["timeouts"]
    if t["connect_seconds"] > 8 or t["statement_seconds"] > 30 or t["lock_seconds"] > 3:
        raise ValueError("Invalid sync timeout limits")
    paths = runtime_paths(d)
    paths["manifests"] = paths["snapshots"] / "manifests"
    return d, paths, str(_path(str(path)))

def runtime_guard():
    """Python daily/range/aggregate entrypoints remain closed; use the single-day permit supervisor."""
    raise RuntimeError("Migration is disabled without a verified execution permit")

def manifest_path(path, paths):
    p = _path(str(path))
    if p.parent != paths["manifests"] or not p.is_file():
        raise ValueError("Invalid manifest location")
    return PinnedFile(p,private=True)

def assert_clear(paths):
    import json
    import re
    from dashboard_files import private_directory
    state=paths["state"]
    if not state.is_dir():
        raise RuntimeError("Persistent state directory missing")
    private_directory(state)
    for path in state.glob("attempt-*.json"):
        a=json.loads(PinnedFile(path,private=True).read_text())
        if not re.fullmatch("[a-f0-9]{32}",a.get("attempt_id","")):raise RuntimeError("Invalid attempt")
        receipt=state/("receipt-"+a["attempt_id"]+".json")
        if not receipt.is_file():raise RuntimeError("Unresolved synchronization attempt")
        done=json.loads(PinnedFile(receipt,private=True).read_text())
        if done.get("verified") is not True or done.get("event")!="sync_success" or any(done.get(k)!=a[k] for k in ("date","attempt_id","sha256")):
            raise RuntimeError("Invalid synchronization receipt")
    for path in state.glob("receipt-*.json"):
        done=json.loads(PinnedFile(path,private=True).read_text())
        if not (state/("attempt-"+done["date"]+".json")).is_file():raise RuntimeError("Orphan receipt")
    if list(state.glob("commit-pending-*.json")) or any(p.is_file() for p in state.glob(".*")):
        raise RuntimeError("Incomplete synchronization state")

def assert_live_profile(config):
    if (config["analysis"]["database"]!="boatrace_analysis" or
        config["source"]["database"]!="devdb" or
        config["source"]["user"]!="boatrace_dashboard_ro"):
        raise RuntimeError("Unexpected live database profile")
