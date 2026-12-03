"""Only isolated configuration tests. Never imports legacy sync programs."""
import copy
import json
import os
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from dashboard_settings import load_settings, validate_settings, runtime_paths, SettingsError

class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="dashboard-settings-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.checkout = self.base / "checkout"
        self.checkout.mkdir()
        template = Path(__file__).resolve().parent.parent / "config/dashboard_settings.example.json"
        self.data = json.loads(template.read_text())
        self.data["runtime_root"] = str(self.base / "runtime")
        self.data["source"]["pgpass_file"] = str(self.base / "private/pgpass")
        for key in ("identity_file", "known_hosts_file"):
            self.data["ssh"][key] = str(self.base / "private" / key)
        self.data["analysis"]["socket_dir"] = str(self.base / "socket")
        self.data["executables"] = {key: str(self.base / "tools" / key) for key in ("python", "php", "ssh")}
        self.path = self.base / "settings.json"

    def save(self):
        self.path.write_text(json.dumps(self.data))
        self.path.chmod(0o600)

    def load(self):
        self.save()
        return load_settings(self.path, checkout_root=self.checkout)

    def test_valid_and_derived_paths_without_creation(self):
        data = self.load()
        self.assertNotEqual(data["analysis"]["database"], data["source"]["database"])
        paths = runtime_paths(data)
        self.assertEqual(set(paths), {"data", "output", "reports", "snapshots", "locks", "logs", "state"})
        self.assertFalse(Path(data["runtime_root"]).exists())

    def test_each_required_setting(self):
        self.save()
        for key in self.data:
            data = copy.deepcopy(self.data)
            del data[key]
            with self.subTest(key=key), self.assertRaises(SettingsError):
                validate_settings(data, checkout_root=self.checkout)
        for section in ("analysis", "source", "ssh", "timeouts", "executables"):
            for key in self.data[section]:
                data = copy.deepcopy(self.data)
                del data[section][key]
                with self.subTest(section=section, key=key), self.assertRaises(SettingsError):
                    validate_settings(data, checkout_root=self.checkout)

    def test_no_environment_or_dotenv_fallback(self):
        with patch.dict(os.environ, {"DB_NAME": "unused", "DB_PASSWORD": "sentinel"}):
            with self.assertRaises(SettingsError):
                load_settings(self.base / "absent", checkout_root=self.checkout)

    def test_bad_values_and_no_secret_in_errors(self):
        for section, key, value in (
            ("source", "host", "password-sentinel"),
            ("analysis", "database", self.data["source"]["database"]),
            ("ssh", "remote_host", "0.0.0.0"),
            ("ssh", "remote_port", 22),
            ("ssh", "host", "-oProxyCommand=sentinel"),
            ("timeouts", "statement_seconds", 91),
            ("timeouts", "child_seconds", True),
            ("timeouts", "lock_seconds", 0),
        ):
            data = copy.deepcopy(self.data)
            data[section][key] = value
            with self.assertRaises(SettingsError) as error:
                validate_settings(data, checkout_root=self.checkout)
            self.assertNotIn(str(value), str(error.exception))

    def test_reject_unknown_secrets(self):
        self.data["source"]["password"] = "password-sentinel"
        with self.assertRaises(SettingsError) as error:
            self.load()
        self.assertNotIn("password-sentinel", str(error.exception))

    def test_paths(self):
        for value in ("relative", "/", "/tmp/../outside", "/tmp/./outside",
                      str(self.checkout / "output"), str(self.base)):
            self.data["runtime_root"] = value
            with self.subTest(value=value), self.assertRaises(SettingsError):
                self.load()
        self.data["runtime_root"] = str(self.base / "runtime")
        link = self.base / "link"
        link.symlink_to(self.checkout, target_is_directory=True)
        self.data["runtime_root"] = str(link / "output")
        with self.assertRaises(SettingsError):
            self.load()

    def test_external_private_config_and_duplicate_keys(self):
        self.save()
        self.path.chmod(0o644)
        with self.assertRaises(SettingsError):
            load_settings(self.path, checkout_root=self.checkout)
        self.path.chmod(0o600)
        self.path.write_text('{"version":1,"version":1}')
        with self.assertRaises(SettingsError):
            load_settings(self.path, checkout_root=self.checkout)
        local = self.checkout / "settings.json"
        local.write_text("{}")
        local.chmod(0o600)
        with self.assertRaises(SettingsError):
            load_settings(local, checkout_root=self.checkout)

    def test_no_network_process_or_file_write_during_load(self):
        self.save()
        before = sorted(str(p.relative_to(self.base)) for p in self.base.rglob("*"))
        real_open=os.open
        def readonly_open(path,flags,*args,**kwargs):
            if flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC):raise AssertionError("file write")
            return real_open(path,flags,*args,**kwargs)
        with patch.object(socket, "socket", side_effect=AssertionError("network")), \
             patch.object(subprocess, "Popen", side_effect=AssertionError("process")), \
             patch.object(Path, "mkdir", side_effect=AssertionError("mkdir")), \
             patch.object(Path, "write_text", side_effect=AssertionError("write")), \
             patch.object(os, "open", side_effect=readonly_open):
            self.assertEqual(load_settings(self.path, checkout_root=self.checkout), self.data)
        self.assertEqual(before, sorted(str(p.relative_to(self.base)) for p in self.base.rglob("*")))

if __name__ == "__main__":
    unittest.main()
