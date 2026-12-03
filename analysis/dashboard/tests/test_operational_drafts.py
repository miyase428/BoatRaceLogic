import importlib
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import unlock_dashboard_agent as helper

class OperationalDrafts(unittest.TestCase):
    def test_auth_helper_noninteractive_is_fail_closed(self):
        with patch.object(helper.os,"execve",side_effect=AssertionError("must not execute")):
            with self.assertRaises(RuntimeError):helper.unlock_request({},interactive=False)
    def test_auth_import_no_execution(self):
        with patch.object(helper.os,"execve",side_effect=AssertionError("must not execute")):
            importlib.reload(helper)
    def test_service_is_only_guarded_draft(self):
        root=Path(__file__).resolve().parents[1]/"systemd-draft"
        service=(root/"boatrace-dashboard-daily.service.in").read_text()
        self.assertIn("--dry-run",service);self.assertIn("KillMode=control-group",service)
        self.assertNotIn("[Install]",service);self.assertNotIn("--apply",service)
        self.assertIn("@CONFIG_PATH@",service)
