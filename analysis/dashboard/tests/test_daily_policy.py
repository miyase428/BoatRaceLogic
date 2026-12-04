import copy
from datetime import date,datetime,timedelta
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import dashboard_execution as ex
import dashboard_daily_policy as daily
from dashboard_files import atomic_json,entry_lock
from test_execution_permit import PermitFixture


def counts(inserts=0,changed=0,extra=0,empty=False):
    return {'status':'dry_run_pass','date':'2026-12-03','snapshot':'fixture','sha256':'0'*64,'under_6':1,
            'counts':{t:{'source':0 if empty else 1,'destination':0 if inserts else (0 if empty else 1),'insert':inserts,'changed':changed if t=='race_master' else 0,'destination_only':extra if t=='race_master' else 0,'same':0 if inserts or empty else 1} for t in ex.TABLES}}

class PolicyFixture(PermitFixture):
    def setUp(self):
        super().setUp();now=int(time.time());today=datetime.fromtimestamp(now,daily.JST).date();end=today-timedelta(days=1);self.today=today;self.end=end
        self.boot=self.root/'bootstrap.json';atomic_json(self.root,self.boot.name,{'event':'sync_success','verified':True,'date':str(end-timedelta(days=1))})
        self.allowed=self.root/'allowed_signers';self.allowed.write_text('fixture public key only');self.allowed.chmod(0o600)
        self.policy={'format':daily.FORMAT,'policy_id':'b'*32,'not_before':now-10,'expires_at':now+3600,'release':self.permit['release'],'config':self.permit['config'],'identity':self.permit['identity'],'legacy':self.permit['legacy'],'actions':['audit','insert'],
            'window':{'audit_from':str(end-timedelta(days=40)),'insert_from':str(end-timedelta(days=10)),'through':str(today+timedelta(days=10)),'bootstrap_through':str(end-timedelta(days=1)),'lookback_days':30,'max_catchup_days':7,'max_scan_days':31,'max_insert_days':7,'max_rows_per_day':5000,'max_rows_per_run':10000,'min_interval_seconds':.1,'completion_max_age_seconds':21600},
            'bootstrap':{'path':str(self.boot),'sha256':ex.digest(self.boot.read_bytes())},'signer':{'allowed_signers':str(self.allowed),'sha256':ex.digest(self.allowed.read_bytes()),'identity':'fixture-producer','namespace':'dashboard-acquisition','producer':'pi815','source_host':self.cfg['ssh']['host']}}
        self.pp=self.root/'policy.json';self.event={'format':daily.COMPLETION,'event_id':'c'*32,'producer':'pi815','source_host':self.cfg['ssh']['host'],'database':'devdb','run_day':str(today),'finished_at':now,'covers_through':str(end),'status':'success','exit_code':0,'tables':{t:'success' for t in ex.TABLES}};self.ep=self.root/'completion.json';self.sig=self.root/'completion.sig';self.sig.write_text('mock signature only');self.sig.chmod(0o600);self.save_policy();self.save_event();self.mock=patch.object(daily,'signature_valid',return_value=True);self.mock.start();self.addCleanup(self.mock.stop)
    def save_policy(self):atomic_json(self.root,self.pp.name,self.policy)
    def save_event(self):atomic_json(self.root,self.ep.name,self.event)
    def valid(self):return daily.validate_policy(self.pp,code_root=self.code)
    def verify(self):return daily.verify_completion(self.policy,self.ep,self.sig)
    def short_window(self):
        self.policy['window']['audit_from']=str(self.end);self.policy['window']['insert_from']=str(self.end);self.save_policy()

class PolicyTests(PolicyFixture):
    def test_valid_policy(self):self.assertEqual(self.valid()[1]['policy_id'],'b'*32)
    def test_inactive_proposal_denied(self):self.policy['format']='dashboard-continuous-policy-proposal/v1';self.save_policy();self.assertRaises(ValueError,self.valid)
    def test_expired_policy(self):self.policy['expires_at']=int(time.time())-1;self.save_policy();self.assertRaises(ValueError,self.valid)
    def test_wide_expiry_denied(self):self.policy['expires_at']+=32*86400;self.save_policy();self.assertRaises(ValueError,self.valid)
    def test_unknown_action(self):self.policy['actions']=['audit','update'];self.save_policy();self.assertRaises(ValueError,self.valid)
    def test_scan_limit(self):self.policy['window']['max_scan_days']=10000;self.save_policy();self.assertRaises(ValueError,self.valid)
    def test_no_throttle_denied(self):self.policy['window']['min_interval_seconds']=0;self.save_policy();self.assertRaises(ValueError,self.valid)
    def test_bad_bootstrap_hash(self):self.policy['bootstrap']['sha256']='f'*64;self.save_policy();self.assertRaises(ValueError,self.valid)
    def test_dry_bootstrap_not_success(self):atomic_json(self.root,self.boot.name,{'event':'dry_run_pass','verified':True,'date':self.policy['window']['bootstrap_through']});self.policy['bootstrap']['sha256']=ex.digest(self.boot.read_bytes());self.save_policy();self.assertRaises(ValueError,self.valid)
    def test_signer_change(self):self.allowed.write_text('changed');self.assertRaises(ValueError,self.valid)
    def test_30days_and_yesterday(self):
        days=daily.plan_days(self.policy,self.event,today=self.today);self.assertEqual(len(days),30);self.assertEqual(days[0]['date'],str(self.today-timedelta(days=30)));self.assertEqual(days[-1]['date'],str(self.end));self.assertNotIn(str(self.today),[x['date'] for x in days])
    def test_long_stop_requires_approval_no_silent_backfill(self):self.policy['window']['bootstrap_through']=str(self.today-timedelta(days=40));self.assertRaises(RuntimeError,daily.plan_days,self.policy,self.event,today=self.today)
    def test_contiguous_missing_not_max_date(self):
        self.policy['window']['bootstrap_through']=str(self.end-timedelta(days=3));days=daily.plan_days(self.policy,self.event,today=self.today,reconciled=[str(self.end-timedelta(days=1)),str(self.end)]);self.assertEqual(sum(x['reason']=='missing_or_unconfirmed' for x in days),3)
    def test_receipt_days_still_reaudited(self):days=daily.plan_days(self.policy,self.event,today=self.today,reconciled=[str(self.end)]);self.assertEqual(len(days),30)
    def test_completion_does_not_cover_yesterday(self):self.event['covers_through']=str(self.end-timedelta(days=1));self.assertRaises(RuntimeError,daily.plan_days,self.policy,self.event,today=self.today)
    def test_failed_acquisition_blocks(self):self.event['status']='failed';self.event['exit_code']=1;self.save_event();self.assertRaises(RuntimeError,self.verify)
    def test_partial_tables_blocks(self):self.event['tables']['race_payouts']='failed';self.save_event();self.assertRaises(RuntimeError,self.verify)
    def test_stale_event(self):self.event['finished_at']-=30000;self.save_event();self.assertRaises(ValueError,self.verify)
    def test_old_run_day(self):self.event['run_day']=str(self.end);self.save_event();self.assertRaises(ValueError,self.verify)
    def test_today_data_event_rejected(self):self.event['covers_through']=str(self.today);self.save_event();self.assertRaises(ValueError,self.verify)
    def test_bad_signature(self):
        with patch.object(daily,'signature_valid',return_value=False):self.assertRaises(ValueError,self.verify)
    def test_wrong_producer(self):self.event['producer']='other';self.save_event();self.assertRaises(ValueError,self.verify)
    def test_wrong_db(self):self.event['database']='other';self.save_event();self.assertRaises(ValueError,self.verify)
    def test_audit_policy_cannot_apply(self):
        self.policy['actions']=['audit'];self.save_policy()
        with patch.object(ex,'CODE_ROOT',self.code):self.assertRaises(ValueError,daily.run_policy,self.pp,self.ep,self.sig,write=True)
    def run_mock(self,write=False,fail=False):
        self.short_window();calls=[]
        def execute(permission):
            value=ex.unique(secure(permission));calls.append(value['mode'])
            if fail:raise RuntimeError('Network/auth/PG unavailable')
            result=counts();result['date']=str(self.end);return {'status':'dry_run_pass','result':result}
        with patch.object(ex,'CODE_ROOT',self.code),patch.object(ex,'execute',execute),patch.object(daily.time,'sleep',return_value=None):result=daily.run_policy(self.pp,self.ep,self.sig,write=write)
        return result,calls
    def test_audit_does_not_create_sync_success(self):
        result,calls=self.run_mock();self.assertEqual(result['status'],'audit_pass');self.assertEqual(calls,['dry-run']);self.assertFalse(any(x['state']=='reconciled_equal' for x in result['days']))
    def test_duplicate_success_no_db_calls(self):
        self.run_mock()
        with patch.object(ex,'CODE_ROOT',self.code),patch.object(ex,'execute',side_effect=AssertionError('No second database call')):self.assertEqual(daily.run_policy(self.pp,self.ep,self.sig)['status'],'duplicate_ignored')
    def test_duplicate_id_different_content(self):
        self.run_mock();self.event['finished_at']-=1;self.save_event()
        with patch.object(ex,'CODE_ROOT',self.code):self.assertRaises(RuntimeError,daily.run_policy,self.pp,self.ep,self.sig)
    def test_failure_no_success_and_no_retry(self):
        with self.assertRaises(RuntimeError):self.run_mock(fail=True)
        with patch.object(ex,'CODE_ROOT',self.code),patch.object(ex,'execute',side_effect=AssertionError('No retry')):self.assertRaises(RuntimeError,daily.run_policy,self.pp,self.ep,self.sig)
    def test_policy_lock_contention(self):
        self.short_window();ledger=self.runtime/'state/policy-ledger';ledger.mkdir(mode=0o700);fd=os.open(ledger,os.O_RDONLY|os.O_DIRECTORY)
        try:
            daily.fcntl.flock(fd,daily.fcntl.LOCK_EX|daily.fcntl.LOCK_NB)
            with patch.object(ex,'CODE_ROOT',self.code):self.assertRaises(BlockingIOError,daily.run_policy,self.pp,self.ep,self.sig)
        finally:os.close(fd)
    def test_policy_mutation_stops_before_apply(self):
        self.short_window()
        def execute(permission):self.pp.write_text('{}');return {'result':counts()}
        with patch.object(ex,'CODE_ROOT',self.code),patch.object(ex,'execute',execute):self.assertRaises(ValueError,daily.run_policy,self.pp,self.ep,self.sig)
    def test_prior_runtime_pending_blocks(self):
        previous=self.root/'previous';previous.mkdir(mode=0o700);(previous/'state').mkdir(mode=0o700);(previous/'locks').mkdir(mode=0o700)
        for kind in ('daily','range','single'):
            with entry_lock(previous/'locks',kind):pass
        atomic_json(previous/'state','execution-attempt-unknown.json',{'approval_id':'a'*32,'permit_sha256':'0'*64});self.policy['legacy']['guarded_runtime_roots']=[str(previous)];self.save_policy()
        with patch.object(ex,'CODE_ROOT',self.code):self.assertRaises(RuntimeError,daily.run_policy,self.pp,self.ep,self.sig)
    def test_nine_locks_include_prior_generation(self):
        previous=self.root/'previous';previous.mkdir(mode=0o700);(previous/'state').mkdir(mode=0o700);(previous/'locks').mkdir(mode=0o700)
        for kind in ('daily','range','single'):
            with entry_lock(previous/'locks',kind):pass
        with ex.fence(self.legacy,self.paths(),[previous]) as (check,locks):
            self.assertEqual(len(locks),9);check()
            with self.assertRaises(BlockingIOError):
                with entry_lock(previous/'locks','single'):pass


def secure(path):return Path(path).read_bytes()

class ReconciliationTests(unittest.TestCase):
    def setUp(self):self.p={'window':{'insert_from':'2026-11-28','max_insert_days':3,'max_rows_per_day':500,'max_rows_per_run':1000,'min_interval_seconds':.1}}
    def run_days(self,read,apply,write=False):
        with patch.object(daily.time,'sleep',return_value=None):return daily.reconcile([{'date':d} for d in ['2026-12-01','2026-12-02','2026-12-03']],self.p,read,apply,lambda *a:None,write=write)
    def test_late_detail_insert_not_removed(self):
        r=counts();r['counts']['race_result_detail'].update(source=2,insert=1);calls=[]
        out=self.run_days(lambda d:copy.deepcopy(r),lambda d,r:(calls.append(d) or {'status':'sync_success'}),write=True);self.assertEqual(len(calls),3);self.assertTrue(all(x['inserted']==1 for x in out))
    def test_changed_stops_all_apply(self):self.assertRaises(RuntimeError,self.run_days,lambda d:counts(changed=1),lambda *a:self.fail('No apply'),True)
    def test_destination_only_stops(self):self.assertRaises(RuntimeError,self.run_days,lambda d:counts(extra=1),lambda *a:self.fail('No delete'),True)
    def test_empty_not_final(self):out=self.run_days(lambda d:counts(empty=True),lambda *a:self.fail('No apply'),True);self.assertTrue(all(x['state']=='empty_unconfirmed' for x in out))
    def test_max_rows_denied_before_apply(self):self.p['window']['max_rows_per_run']=1;self.assertRaises(RuntimeError,self.run_days,lambda d:counts(inserts=1),lambda *a:self.fail('No apply'),True)
    def test_failure_stops_later_dates(self):
        calls=[]
        def apply(day,r):
            calls.append(day)
            if day=='2026-12-02':raise RuntimeError('Midrun failure')
            return {'status':'sync_success'}
        self.assertRaises(RuntimeError,self.run_days,lambda d:counts(inserts=1),apply,True);self.assertEqual(calls,['2026-12-01','2026-12-02'])
    def test_audit_never_calls_apply(self):out=self.run_days(lambda d:counts(inserts=1),lambda *a:self.fail('Read only'),False);self.assertTrue(all(x['state']=='needs_insert' for x in out))
    def test_older_than_scope_reports_stop(self):self.p['window']['insert_from']='2026-12-02';self.assertRaises(RuntimeError,self.run_days,lambda d:counts(inserts=1),lambda *a:self.fail('No backfill'),True)

class RealCompletionSignature(PolicyFixture):
    def setUp(self):
        super().setUp();self.mock.stop();self.realkey=self.root/'fixture-signing-key'
        # Ephemeral signature fixture only, never installed in SSH auth or copied to a user key store.
        z=subprocess.run(['ssh-keygen','-q','-t','ed25519','-N','','-f',str(self.realkey)],capture_output=True,timeout=5);self.assertEqual(z.returncode,0)
        self.allowed.write_text('fixture-producer '+Path(str(self.realkey)+'.pub').read_text());self.allowed.chmod(0o600);self.policy['signer']['sha256']=ex.digest(self.allowed.read_bytes());self.save_policy()
        z=subprocess.run(['ssh-keygen','-Y','sign','-f',str(self.realkey),'-n','dashboard-acquisition',str(self.ep)],capture_output=True,timeout=5);self.assertEqual(z.returncode,0);self.sig=Path(str(self.ep)+'.sig');self.sig.chmod(0o600)
    def test_real_ed25519_completion_signature(self):self.assertEqual(self.verify()[2]['status'],'success')
    def test_tamper_rejected(self):self.event['event_id']='d'*32;self.save_event();self.assertRaises(ValueError,self.verify)

class CrossGenerationPolicyBarriers(PolicyFixture):
    def test_manual_single_cannot_ignore_policy_pending(self):
        ledger=self.runtime/'state/policy-ledger';ledger.mkdir(mode=0o700);atomic_json(ledger,'policy-attempt-fixture.json',{'policy_id':'x'})
        self.assertRaises(RuntimeError,ex.assert_execution_clear,self.paths())
    def test_previous_generation_policy_pending_blocks(self):
        previous=self.root/'previous';previous.mkdir(mode=0o700);(previous/'state').mkdir(mode=0o700);ledger=previous/'state/policy-ledger';ledger.mkdir(mode=0o700);atomic_json(ledger,'policy-attempt-fixture.json',{'policy_id':'x'})
        self.assertRaises(RuntimeError,ex.assert_all_clear,self.paths(),[previous])
    def test_cannot_borrow_policy_attempt_without_held_parent_lock(self):
        ledger=self.runtime/'state/policy-ledger';ledger.mkdir(mode=0o700);p=ledger/'policy-attempt-fixture.json';atomic_json(ledger,p.name,{'policy_id':'x'})
        self.assertRaises(RuntimeError,ex.assert_execution_clear,self.paths(),p)
