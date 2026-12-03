"""Isolated dashboard configuration validation. No connections or file creation.

Used explicitly by migrated synchronization adapters. Values must come from an explicit
external JSON file; never fall back to .env or process environment.
"""
import json
import re
import stat
from dashboard_files import secure_read
from pathlib import Path

class SettingsError(ValueError):
    """Messages deliberately never include user-supplied values."""

def _fail():
    raise SettingsError("Invalid or incomplete dashboard settings")

def _keys(value, expected):
    if not isinstance(value, dict) or set(value) != set(expected):
        _fail()

def _path(value):
    if not isinstance(value, str) or not value.startswith("/") or re.search(r"[\x00-\x20\x7f;\\\\]", value):
        _fail()
    p = Path(value)
    if "//" in value or ".." in p.parts or "." in value.split("/") or str(p) != value or value == "/":
        _fail()
    if any(q.is_symlink() for q in (p, *p.parents)):
        _fail()
    return p

def _within(path, parent):
    return path == parent or parent in path.parents

def _identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", value):
        _fail()

def _integer(value, lower, upper):
    if type(value) is not int or not lower <= value <= upper:
        _fail()

def validate_settings(data, *, checkout_root):
    """Validate a caller-owned object; return it without I/O side effects.

    This is configuration validation, not proof of DB roles, host identities or
    filesystem safety at use time. Consumers must recheck before every operation.
    """
    _keys(data, ("version", "runtime_root", "analysis", "source", "ssh",
                 "timeouts", "timezone", "executables"))
    if type(data["version"]) is not int or data["version"] != 1:
        _fail()
    checkout = _path(str(checkout_root))
    runtime = _path(data["runtime_root"])
    if _within(runtime, checkout) or _within(checkout, runtime):
        _fail()
    a, s, ssh = data["analysis"], data["source"], data["ssh"]
    _keys(a, ("socket_dir", "port", "database", "user"))
    _keys(s, ("host", "port", "database", "user", "pgpass_file"))
    _keys(ssh, ("host", "user", "identity_file", "agent_socket",
                "known_hosts_file", "remote_host", "remote_port"))
    _path(a["socket_dir"])
    for item in (a, s):
        _identifier(item["database"])
        _identifier(item["user"])
        _integer(item["port"], 1, 65535)
    if a["database"] == s["database"] or s["host"] != "127.0.0.1":
        _fail()
    if ssh["remote_host"] != "127.0.0.1" or ssh["remote_port"] != 5432:
        _fail()
    if not isinstance(ssh["host"], str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}", ssh["host"]):
        _fail()
    _identifier(ssh["user"])
    for value in (s["pgpass_file"], ssh["identity_file"], ssh["known_hosts_file"]):
        p = _path(value)
        if _within(p, checkout) or _within(p, runtime):
            _fail()
    if ssh["agent_socket"] is not None:
        p = _path(ssh["agent_socket"])
        if _within(p, checkout) or _within(p, runtime):
            _fail()
    _keys(data["timeouts"], ("connect_seconds", "statement_seconds",
                             "lock_seconds", "child_seconds"))
    for key, upper in (("connect_seconds", 30), ("statement_seconds", 90),
                       ("lock_seconds", 10), ("child_seconds", 120)):
        _integer(data["timeouts"][key], 1, upper)
    t = data["timeouts"]
    if not t["lock_seconds"] <= t["statement_seconds"] < t["child_seconds"] or t["connect_seconds"] >= t["child_seconds"]:
        _fail()
    if data["timezone"] != "Asia/Tokyo":
        _fail()
    _keys(data["executables"], ("python", "php", "ssh"))
    for value in data["executables"].values():
        _path(value)
    return data

def runtime_paths(data):
    """Derived locations only; does not mkdir or touch anything."""
    root = _path(data["runtime_root"])
    return {name: root / name for name in
            ("data", "output", "reports", "snapshots", "locks", "logs", "state")}

def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            _fail()
        result[key] = value
    return result

def load_settings(path, *, checkout_root, expected_digest=None):
    """Read one explicitly supplied, private external JSON file.

    Authentication files are only referenced, never read by this loader.
    """
    try:
        config_path = _path(str(path))
        checkout = _path(str(checkout_root))
        if _within(config_path, checkout):
            _fail()
        raw=secure_read(config_path,private=True,limit=65536)
        if expected_digest is not None:
            import hashlib
            if hashlib.sha256(raw).hexdigest()!=expected_digest:_fail()
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
        return validate_settings(data, checkout_root=checkout)
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        raise SettingsError("Invalid or incomplete dashboard settings") from None
