import contextlib
import copy
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import dashboard_execution as ex
from dashboard_files import atomic_json,entry_lock
from dashboard_process import run_owned

class PermitFixture(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='dashboard-permit-');self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.release=self.root/'release';self.release.mkdir(mode=0o700);self.code=self.release/'source';self.code.mkdir(mode=0o700);(self.release/'metadata').mkdir(mode=0o700)
        self.runtime=self.root/'runtime';self.runtime.mkdir(mode=0o700)
        for name in ('state','locks','logs','snapshots'):(self.runtime/name).mkdir(mode=0o700)
        (self.runtime/'snapshots/manifests').mkdir(mode=0o700)
        self.legacy=self.root/'legacy';self.legacy.mkdir(mode=0o700);(self.legacy/'analysis').mkdir(mode=0o700);self.old=self.legacy/'output/sync-trial';self.old.mkdir(parents=True,mode=0o700);(self.old/'daily-state').mkdir(mode=0o700)
        for name in ex.LEGACY_ENTRIES:(self.legacy/'analysis'/name).write_text('# inert fixture')
        for name in ('daily-state/daily.lock','dashboard-sync-range.lock','dashboard-sync.lock'):(self.old/name).touch(mode=0o600)
        product=self.code/'fixture.txt';product.write_text('inert');product.chmod(0o644)
        self.manifest={'commit':'1'*40,'tree':'2'*40,'product_files':{'fixture.txt':{'sha256':ex.digest(product.read_bytes()),'bytes':5,'mode':0o644}}};atomic_json(self.release/'metadata','product-manifest.json',self.manifest)
        template=Path(__file__).resolve().parents[3]/'config/dashboard_settings.example.json';self.cfg=json.loads(template.read_text());self.cfg['runtime_root']=str(self.runtime)
        self.cfg['analysis']['database']='boatrace_analysis';self.cfg['source']['database']='devdb';self.cfg['source']['user']='boatrace_dashboard_ro';self.cfg['analysis']['socket_dir']='/run/postgresql';self.cfg['executables']={k:str(Path(v).resolve()) for k,v in {'python':sys.executable,'php':'/usr/bin/php','ssh':'/usr/bin/ssh'}.items()}
        self.cfgpath=self.root/'settings.json';atomic_json(self.root,'settings.json',self.cfg)
        now=int(time.time());self.permit={'format':ex.FORMAT,'approval_id':'a'*32,'mode':'dry-run','date':'2026-11-28','not_before':now-1,'expires_at':now+300,'release':{'root':str(self.release),'commit':'1'*40,'tree':'2'*40,'manifest_sha256':ex.digest((self.release/'metadata/product-manifest.json').read_bytes())},'config':{'path':str(self.cfgpath),'sha256':ex.digest(self.cfgpath.read_bytes())},'identity':ex.identities(self.cfg),'legacy':{'root':str(self.legacy),'files':{n:ex.digest((self.legacy/'analysis'/n).read_bytes()) for n in ex.LEGACY_ENTRIES},'exclusive_manual_boundary':True},'snapshot':None,'manifest':None,'insert_counts':None}
        self.path=self.root/'permit.json';self.save()
    def save(self):atomic_json(self.root,'permit.json',self.permit)
    def validate(self):return ex.validate_permit(self.path,code_root=self.code)
    def reject(self):
        self.save()
        with self.assertRaises((ValueError,RuntimeError,KeyError)):self.validate()
    def paths(self):return {'state':self.runtime/'state','locks':self.runtime/'locks','manifests':self.runtime/'snapshots/manifests'}
    def apply(self):
        self.permit['mode']='apply';snapdir=self.runtime/'snapshots/prepare-fixture';snapdir.mkdir(mode=0o700)
        counts={t:{'insert':1,'source':1,'destination':0,'same':0,'changed':0,'destination_only':0} for t in ex.TABLES}
        snapshot={'date':self.permit['date'],'source':{'db':self.cfg['source']['database'],'usr':self.cfg['source']['user'],'ro':'on'},'destination_database':self.cfg['analysis']['database'],'counts':counts,'tables':{t:[] for t in ex.TABLES},'columns':{t:[] for t in ex.TABLES}}
        atomic_json(snapdir,'snapshot.json',snapshot);sp=snapdir/'snapshot.json';self.permit['snapshot']={'path':str(sp),'sha256':ex.digest(sp.read_bytes())}
        plan={'format':'dashboard-sync-range/v1','days':{self.permit['date']:{'snapshot':str(sp),'sha256':self.permit['snapshot']['sha256']}}};atomic_json(self.runtime/'snapshots/manifests','fixture.json',plan);mp=self.runtime/'snapshots/manifests/fixture.json';self.permit['manifest']={'path':str(mp),'sha256':ex.digest(mp.read_bytes())};self.permit['insert_counts']={t:1 for t in ex.TABLES};self.save()
        return {'date':self.permit['date'],'status':'dry_run_pass','snapshot':str(sp),'sha256':self.permit['snapshot']['sha256'],'counts':counts}

class PermitValidation(PermitFixture):
    def test_valid_dry(self):self.assertEqual(self.validate()[1]['mode'],'dry-run')
    def test_owned_legacy755_allowed(self):self.legacy.chmod(0o755);self.assertEqual(self.validate()[1]['mode'],'dry-run')
    def test_writable_legacy_rejected(self):self.legacy.chmod(0o777);self.assertRaises(ValueError,self.validate)
    def test_missing(self):self.path.unlink();self.assertRaises(ValueError,self.validate)
    def test_corrupt(self):self.path.write_text('{');self.assertRaises(ValueError,self.validate)
    def test_expired(self):self.permit['expires_at']=int(time.time())-1;self.reject()
    def test_future(self):self.permit['date']='2099-01-01';self.reject()
    def test_today(self):self.permit['date']=ex.datetime.now(ex.ZoneInfo('Asia/Tokyo')).date().isoformat();self.reject()
    def test_other_mode(self):self.permit['mode']='daily';self.reject()
    def test_release_commit(self):self.permit['release']['commit']='3'*40;self.reject()
    def test_release_manifest(self):self.permit['release']['manifest_sha256']='3'*64;self.reject()
    def test_product_changed(self):(self.code/'fixture.txt').write_text('bad');self.assertRaises(ValueError,self.validate)
    def test_product_mode(self):(self.code/'fixture.txt').chmod(0o755);self.assertRaises(ValueError,self.validate)
    def test_config_changed(self):self.cfgpath.write_text('{}');self.assertRaises(ValueError,self.validate)
    def test_identity(self):self.permit['identity']['analysis']['user']='unapproved';self.reject()
    def test_missing_boundary(self):self.permit['legacy']['exclusive_manual_boundary']=False;self.reject()
    def test_legacy_changed(self):(self.legacy/'analysis/dashboard_sync.php').write_text('changed');self.assertRaises(ValueError,self.validate)
    def test_dry_cannot_carry_apply_reference(self):self.permit['snapshot']={'path':'x','sha256':'y'};self.reject()
    def test_apply_valid_fixture(self):self.apply();self.assertEqual(self.validate()[1]['mode'],'apply')
    def test_apply_changed_snapshot(self):result=self.apply();Path(result['snapshot']).write_text('{}');self.assertRaises(ValueError,self.validate)
    def test_apply_changed_manifest(self):self.apply();Path(self.permit['manifest']['path']).write_text('{}');self.assertRaises(ValueError,self.validate)
    def test_apply_counts(self):self.apply();self.permit['insert_counts']['race_master']=2;self.reject()
    def test_unapproved_day(self):self.apply();self.permit['date']='2026-11-27';self.reject()
    def test_recheck_changed_source_or_target(self):
        result=self.apply();Path(result['snapshot']).write_text('{"changed_source_or_target":true}');self.assertRaises(RuntimeError,ex.verify_fresh,self.permit,result)
    def test_recheck_changed_counts(self):
        result=self.apply();result['counts']['race_master']['insert']=0;self.assertRaises(RuntimeError,ex.verify_fresh,self.permit,result)
    def test_new_unresolved_attempt(self):
        atomic_json(self.runtime/'state','attempt-2026-11-28.json',{});self.assertRaises((RuntimeError,ValueError,KeyError),ex.assert_execution_clear,self.paths())
    def test_execution_crash_blocks(self):
        atomic_json(self.runtime/'state','execution-attempt-fixture.json',{'approval_id':'a'*32,'permit_sha256':'0'*64});self.assertRaises(RuntimeError,ex.assert_execution_clear,self.paths())

class FenceTests(PermitFixture):
    def test_legacy_peer_rejected(self):
        with (self.old/'dashboard-sync.lock').open('rb') as f:
            ex.fcntl.flock(f,ex.fcntl.LOCK_EX|ex.fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):
                with ex.fence(self.legacy,self.paths()):pass
    def test_new_peer_rejected(self):
        with entry_lock(self.runtime/'locks','single'):
            with self.assertRaises(BlockingIOError):
                with ex.fence(self.legacy,self.paths()):pass
    def test_all_six_locks_held(self):
        with ex.fence(self.legacy,self.paths()) as (check,locks):
            self.assertEqual(len(locks),6);check()
            for lock in locks:
                fd=os.open(lock['path'],os.O_RDONLY)
                try:self.assertRaises(BlockingIOError,ex.fcntl.flock,fd,ex.fcntl.LOCK_EX|ex.fcntl.LOCK_NB)
                finally:os.close(fd)
    def test_legacy_replacement(self):
        with ex.fence(self.legacy,self.paths()) as (check,locks):
            p=self.old/'dashboard-sync.lock';p.rename(self.old/'moved');p.touch(mode=0o600);self.assertRaises(RuntimeError,check)
    def test_new_replacement(self):
        with ex.fence(self.legacy,self.paths()) as (check,locks):
            p=self.runtime/'locks/single';p.rename(self.runtime/'locks/moved');p.mkdir(mode=0o700);self.assertRaises(ValueError,check)
    def test_legacy_pending(self):atomic_json(self.old,'commit-pending-fixture.json',{});self.assertRaises(RuntimeError,ex.assert_legacy_clear,self.legacy)
    def test_owned_child_reaped_before_fence_release(self):
        pidfile=self.root/'child.pid'
        script=self.root/'wait.py';script.write_text("import os,time\nfrom pathlib import Path\nPath("+repr(str(pidfile))+").write_text(str(os.getpid()))\ntime.sleep(20)\n")
        with ex.fence(self.legacy,self.paths()) as (check,locks):
            start=time.monotonic()
            def changed():
                check()
                if time.monotonic()-start>.3:raise RuntimeError('Injected lock change')
            with self.assertRaises(RuntimeError):run_owned([sys.executable,'-B',str(script)],5,checkpoint=changed)
            self.assertFalse(Path('/proc',pidfile.read_text()).exists());check()

class ExecutionFlow(PermitFixture):
    def run_flow(self,mode='dry-run',fail=False):
        result=self.apply() if mode=='apply' else {'status':'dry_run_pass','date':self.permit['date'],'counts':{t:{'insert':1} for t in ex.TABLES},'snapshot':'fixture','sha256':'0'*64}
        visited=[]
        def child(command,*a,**kw):
            kw['checkpoint']();visited.append('apply' if '--apply' in command else 'dry-run')
            if fail:raise RuntimeError('Injected response loss')
            out=dict(result)
            if '--apply' in command:out['status']='sync_success'
            return 0,json.dumps(out),''
        with patch.object(ex,'CODE_ROOT',self.code),patch.object(ex,'run_owned',child):receipt=ex.execute(self.path)
        return receipt,visited
    def test_dry_success_and_reuse_rejected(self):
        receipt,visited=self.run_flow();self.assertEqual(visited,['dry-run']);self.assertEqual(receipt['status'],'dry_run_pass')
        with patch.object(ex,'CODE_ROOT',self.code):self.assertRaises(RuntimeError,ex.execute,self.path)
    def test_apply_preflight_then_apply_fixture_only(self):receipt,visited=self.run_flow('apply');self.assertEqual(visited,['dry-run','apply']);self.assertEqual(receipt['status'],'sync_success')
    def test_failure_leaves_barrier_no_receipt(self):
        with self.assertRaises(RuntimeError):self.run_flow(fail=True)
        self.assertTrue(list((self.runtime/'state').glob('execution-attempt-*')));self.assertFalse(list((self.runtime/'state').glob('execution-receipt-*')))
        self.assertRaises(RuntimeError,ex.assert_execution_clear,self.paths())

class PhpSessionGate(PermitFixture):
    def setup_php(self,force=None):
        source=Path(__file__).resolve().parents[1]
        for name in ('dashboard_settings.php','dashboard_io.php','dashboard_authorization.php'):
            rel='analysis/dashboard/'+name;p=self.code/rel;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes((source/name).read_bytes());p.chmod(0o644)
            self.manifest['product_files'][rel]={'sha256':ex.digest(p.read_bytes()),'bytes':p.stat().st_size,'mode':0o644}
        rel='analysis/dashboard/dashboard_sync.php';p=self.code/rel
        code="<?php require __DIR__.'/dashboard_settings.php';$o=getopt('',['config:','config-sha256:','date:','dry-run','apply']);$c=dashboardLoadSyncSettings($o['config']);dashboardRuntimeGuard($c,'sync',$o['date'],"+(repr(force) if force else "isset($o['apply'])?'apply':'dry-run'")+",$o);echo json_encode(['status'=>'dry_run_pass','date'=>$o['date'],'snapshot'=>'fixture','sha256'=>str_repeat('0',64),'counts'=>[]]);"
        p.write_text(code);p.chmod(0o644);self.manifest['product_files'][rel]={'sha256':ex.digest(p.read_bytes()),'bytes':p.stat().st_size,'mode':0o644}
        atomic_json(self.release/'metadata','product-manifest.json',self.manifest);self.permit['release']['manifest_sha256']=ex.digest((self.release/'metadata/product-manifest.json').read_bytes());self.save()
    def test_actual_php_guard_accepts_verified_ancestor(self):
        self.setup_php()
        with patch.object(ex,'CODE_ROOT',self.code):receipt=ex.execute(self.path)
        self.assertEqual(receipt['status'],'dry_run_pass')
    def test_php_dry_permit_cannot_apply(self):
        self.setup_php('apply')
        with patch.object(ex,'CODE_ROOT',self.code):self.assertRaises(RuntimeError,ex.execute,self.path)
        self.assertFalse(list((self.runtime/'state').glob('execution-receipt-*')))

class AdditionalFailureSafety(PermitFixture):
    def test_parent_directory_move_detected_even_same_lock_inode(self):
        with ex.fence(self.legacy,self.paths()) as (check,locks):
            self.old.rename(self.old.with_name('moved'));self.old.mkdir(mode=0o700)
            for name in ('dashboard-sync.lock','dashboard-sync-range.lock'):(self.old.with_name('moved')/name).rename(self.old/name)
            self.assertRaises(ValueError,check)
    def test_receipt_published_then_failed_is_quarantined(self):
        state=self.runtime/'state';name='execution-receipt-fixture.json'
        def fail_after(directory,filename,obj):atomic_json(directory,filename,obj);raise OSError('Injected persistence failure')
        with patch.object(ex,'atomic_json',fail_after):self.assertRaises(OSError,ex.finalize_execution,state,name,{'status':'dry_run_pass'})
        self.assertFalse((state/name).exists());self.assertTrue(list(state.glob('execution-incomplete-*')))

class ParentDeathFence(PermitFixture):
    def test_sigkill_parent_inherited_fence_lasts_until_child_cleanup(self):
        childfile=self.root/'owned-child.pid';child=self.root/'owned.py'
        child.write_text("import signal,time,os\nfrom pathlib import Path\nsignal.signal(signal.SIGTERM,signal.SIG_IGN)\nPath("+repr(str(childfile))+").write_text(str(os.getpid()))\ntime.sleep(20)\n")
        owner=self.root/'owner.py';owner.write_text("import sys\nfrom pathlib import Path\nsys.path.insert(0,"+repr(str(Path(__file__).resolve().parents[1]))+")\nfrom dashboard_execution import fence\nfrom dashboard_process import run_owned\nwith fence("+repr(str(self.legacy))+",{'locks':Path("+repr(str(self.runtime/'locks'))+")}):\n run_owned([sys.executable,'-B',"+repr(str(child))+"],10)\n")
        proc=subprocess.Popen([sys.executable,'-B',str(owner)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            deadline=time.monotonic()+4
            while not childfile.exists() and time.monotonic()<deadline:time.sleep(.01)
            self.assertTrue(childfile.exists());pid=int(childfile.read_text());proc.kill();proc.wait(timeout=2)
            fd=os.open(self.old/'dashboard-sync.lock',os.O_RDONLY)
            try:
                self.assertRaises(BlockingIOError,ex.fcntl.flock,fd,ex.fcntl.LOCK_EX|ex.fcntl.LOCK_NB)
                deadline=time.monotonic()+5
                while Path('/proc',str(pid)).exists() and time.monotonic()<deadline:time.sleep(.02)
                self.assertFalse(Path('/proc',str(pid)).exists())
                # The subreaper closes inherited lock FDs only after wait/reap and output draining.
                deadline=time.monotonic()+3
                while True:
                    try:ex.fcntl.flock(fd,ex.fcntl.LOCK_EX|ex.fcntl.LOCK_NB);break
                    except BlockingIOError:
                        if time.monotonic()>=deadline:raise
                        time.sleep(.02)
                ex.fcntl.flock(fd,ex.fcntl.LOCK_UN)
            finally:os.close(fd)
        finally:
            if proc.poll() is None:proc.terminate();proc.wait(timeout=3)
