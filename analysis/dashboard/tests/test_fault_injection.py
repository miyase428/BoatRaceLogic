"""C3 safety assertions. Failures are retained; no expectedFailure or skips.

No production CLI is invoked. PHP uses a fake PDO class without the PDO extension.
Process tests only run the fixed artificial observer/fixture with PIDfd cleanup.
"""
import ast
import contextlib
import copy
import errno
import fcntl
import hashlib
import json
import io
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
CODE=HERE.parent
sys.path.insert(0,str(CODE));sys.path.insert(0,str(CODE.parent))
from dashboard_settings import load_settings, SettingsError
from dashboard_runtime import manifest_path
from dashboard_state import write_state
import dashboard_daily_sync as daily
import dashboard_sync_range as ranges

BLOCKED="proc_open,exec,shell_exec,system,passthru,popen,fsockopen,pfsockopen,stream_socket_client,stream_socket_server,socket_create,curl_init,dl"
PHP=["/usr/bin/php","-n","-d","extension=posix","-d","display_errors=stderr","-d","disable_functions="+BLOCKED,str(HERE/"php_transaction_faults.php")]
DAY="2026-11-28"

def setUpModule():
    # Permanent for this isolated test-runner process; no real socket, including Unix.
    def audit(event,args):
        if event.startswith("socket."):raise AssertionError("C3 network forbidden")
    sys.addaudithook(audit)

class TransactionTests(unittest.TestCase):
    def run_case(self,case):
        with tempfile.TemporaryDirectory(prefix="dashboard-tx-fault-") as tmp:
            for n in ("logs","state"):(Path(tmp)/n).mkdir()
            p=subprocess.run(PHP,input=json.dumps({"root":tmp,"scenario":case}),
                             capture_output=True,text=True,timeout=5)
            rows=[json.loads(l) for l in p.stdout.splitlines() if l.startswith("{")]
            self.assertTrue(rows,"fixture adapter did not produce metrics")
            return p.returncode,rows[-1]

def transaction_test(case):
    def check(self):
        code,m=self.run_case(case)
        if case=="normal":
            self.assertEqual(code,0);self.assertEqual(m["persisted_rows"],3)
            self.assertFalse(m["pending"]);self.assertIn("sync_success",m["events"])
        elif case in ("commit_disconnect_no_apply","commit_response_lost"):
            self.assertNotEqual(code,0);self.assertEqual(m["commits"],1)
            self.assertTrue(m["pending"]);self.assertIn("commit_result_unknown",m["events"])
            self.assertEqual(m["persisted_rows"],0 if case=="commit_disconnect_no_apply" else 3)
        elif case in ("post_mismatch","post_connect_fail","post_log_fail","verified_rename_fail"):
            self.assertNotEqual(code,0);self.assertEqual(m["persisted_rows"],3)
            self.assertTrue(m["pending"])
            # A finalization failure must not leave a sync-success event.
            self.assertNotIn("sync_success",m["events"])
        elif case=="rollback_fail":
            self.assertNotEqual(code,0)
            self.assertTrue(m["pending"],"rollback failure needs a durable stop barrier")
            self.assertIn("rollback_result_unknown",m["events"])
        else:
            self.assertNotEqual(code,0);self.assertEqual(m["commits"],0)
            self.assertEqual(m["persisted_rows"],0)
            self.assertNotIn("sync_success",m["events"])
    return check

for case in ("normal","begin_fail","preflight_fail","insert_fail","precommit_mismatch",
             "precommit_disconnect","commit_disconnect_no_apply","commit_response_lost",
             "post_mismatch","post_connect_fail","rollback_fail","pre_log_fail",
             "post_log_fail","pending_fail","verified_rename_fail"):
    setattr(TransactionTests,"test_"+case,transaction_test(case))

class ProcessTests(unittest.TestCase):
    def observe(self,mode):
        p=subprocess.run([sys.executable,"-B",str(HERE/"process_observer.py"),mode],
                         capture_output=True,text=True,timeout=12)
        self.assertEqual(p.returncode,0,p.stderr)
        result=json.loads(p.stdout)
        self.assertTrue(result["cleanup"],"fixture-owned processes not reaped")
        return result

    def test_normal(self):self.assertEqual(self.observe("normal")["outcome"],"normal")
    def test_error(self):self.assertEqual(self.observe("error")["outcome"],"stopped")
    def test_timeout(self):self.assertEqual(self.observe("timeout")["outcome"],"stopped")
    def test_sigterm_ignored(self):self.assertEqual(self.observe("ignore")["outcome"],"stopped")
    def test_detached_grandchild_reaped_by_product(self):
        self.assertFalse(self.observe("detached")["surviving_fixture_child"],
                         "production timeout fragment leaves an escaped grandchild")

    def test_keyboard_interrupt_cleanup(self):
        from dashboard_process import run_owned
        class Child:
            killed=False
            calls=0
            stdin=io.StringIO()
            def communicate(self,**kw):
                self.calls+=1
                if self.calls==1:raise KeyboardInterrupt()
                return "", ""
            def terminate(self):self.killed=True
            def kill(self):self.killed=True
        child=Child()
        with patch("dashboard_process.subprocess.Popen",return_value=child):
            with self.assertRaises(KeyboardInterrupt):run_owned(["artificial"],1)
        self.assertTrue(child.killed,"interruption must clean up the owned supervisor")

class FileAndLockTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="dashboard-file-fault-")
        self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.checkout=self.root/"checkout";self.checkout.mkdir()
        self.data=json.loads((CODE.parents[1]/"config/dashboard_settings.example.json").read_text())
        self.data["runtime_root"]=str(self.root/"runtime")
        self.data["analysis"]["socket_dir"]=str(self.root/"fixture-socket")
        self.data["source"]["pgpass_file"]=str(self.root/"private/pass")
        for k in ("identity_file","known_hosts_file"):self.data["ssh"][k]=str(self.root/"private"/k)
        self.data["executables"]={k:str(self.root/"tools"/k) for k in ("python","php","ssh")}
        self.config=self.root/"config.json";self.config.write_text(json.dumps(self.data));self.config.chmod(0o600)


    def test_config_replaced_after_stat(self):
        original=os.read;armed=True
        def replaced(fd,size):
            nonlocal armed
            if armed:
                armed=False
                other=self.root/"replacement"
                other.write_text(json.dumps(self.data));other.chmod(0o666)
                os.replace(other,self.config)
            return original(fd,size)
        with patch("dashboard_files.os.read",replaced):
            with self.assertRaises(SettingsError):load_settings(self.config,checkout_root=self.checkout)
        self.assertFalse(armed,"replacement was actually injected")


    def test_config_change_between_parent_and_child(self):
        ranges.configure_runtime(str(self.config))
        self.data["source"]["database"]="replacement_source"
        self.config.write_text(json.dumps(self.data))
        with self.assertRaises(RuntimeError):ranges.single_command(DAY,"dry-run")


    def test_snapshot_parent_replaced_after_check(self):
        ranges.configure_runtime(str(self.config))
        run=ranges.OUT/"prepare-fixture";run.mkdir(parents=True)
        path=run/"snapshot.json";raw=json.dumps({"date":DAY,"tables":{},"columns":{}}).encode()
        path.write_bytes(raw);path.chmod(0o600)
        outside=self.root/"outside";outside.mkdir();(outside/"snapshot.json").write_bytes(raw)
        original=os.read;armed=True
        def swapped(fd,size):
            nonlocal armed
            if armed:
                armed=False
                run.rename(run.with_name("original"))
                run.symlink_to(outside,target_is_directory=True)
            return original(fd,size)
        with patch("dashboard_files.os.read",swapped):
            with self.assertRaises((RuntimeError,ValueError)):
                ranges.load_snapshot(path,hashlib.sha256(raw).hexdigest(),DAY)
        self.assertFalse(armed,"parent swap was actually injected")


    def test_manifest_replaced_after_path_validation(self):
        paths={"manifests":self.root/"manifests"};paths["manifests"].mkdir()
        path=paths["manifests"]/"plan.json";path.write_text('{"approved":"first"}');path.chmod(0o600)
        validated=manifest_path(path,paths)
        replacement=self.root/"new.json";replacement.write_text('{"approved":"replacement"}');replacement.chmod(0o600)
        os.replace(replacement,path)
        with self.assertRaises(ValueError):validated.read_text()

    def test_lock_double_peer_and_stale_file(self):
        path=self.root/"lock"
        with path.open("a") as a,path.open("a") as b:
            fcntl.flock(a,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):fcntl.flock(b,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with path.open("a") as c:fcntl.flock(c,fcntl.LOCK_EX|fcntl.LOCK_NB)

    def test_distinct_parent_locks_no_deadlock(self):
        with contextlib.ExitStack() as stack:
            for name in ("daily.lock","range.lock","single.lock"):
                f=stack.enter_context((self.root/name).open("a"))
                fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)


    def test_lock_path_replacement(self):
        from dashboard_files import entry_lock
        with entry_lock(self.root,"single"):
            (self.root/"single").rename(self.root/"replaced-locked-directory")
            (self.root/"single").mkdir(mode=0o700)
            with self.assertRaises(BlockingIOError):
                with entry_lock(self.root,"single"):pass
    def test_pending_corrupt_json_still_blocks_retry(self):
        daily.STATE=self.root
        daily.PATHS={"state":self.root}
        (self.root/("commit-pending-"+DAY+".json")).write_text("{")
        with self.assertRaises(RuntimeError):
            daily.scan([DAY],run=lambda *a:self.fail("must not run"))

    def test_corrupt_snapshot_never_adopted(self):
        ranges.configure_runtime(str(self.config))
        run=ranges.OUT/"prepare-fixture";run.mkdir(parents=True)
        p=run/"snapshot.json";p.write_text("{")
        with self.assertRaises(ValueError):
            ranges.load_snapshot(p,hashlib.sha256(p.read_bytes()).hexdigest(),DAY)

def state_failure(kind):
    def check(self):
        old=self.root/"status.json";old.write_text('{"status":"previous"}')
        if kind=="replace":
            manager=patch("dashboard_files.os.replace",side_effect=PermissionError(errno.EACCES,"fixture"))
        elif kind=="interrupt":
            def partial(value,stream,**kwargs):
                stream.write('{"status":')
                raise KeyboardInterrupt()
            manager=patch("dashboard_files.json.dump",partial)
        else:
            manager=patch("dashboard_files.os.fsync",side_effect=OSError(errno.ENOSPC if kind=="full" else errno.EACCES,"fixture"))
        with manager:
            with self.assertRaises((OSError,KeyboardInterrupt)):write_state(self.root,"status.json",{"status":"next"})
        self.assertEqual(json.loads(old.read_text())["status"],"previous")
        self.assertFalse(list(self.root.glob(".status.json.*")),"interrupted writes leave temporary files")
    return check

for kind in ("full","permissions","replace","interrupt"):
    setattr(FileAndLockTests,"test_state_write_"+kind,state_failure(kind))

if __name__=="__main__":unittest.main()
