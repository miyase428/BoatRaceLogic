import copy,fcntl,json,subprocess,tempfile,unittest
from datetime import datetime,timedelta
from pathlib import Path
from analysis.prerace.tests.input_fixtures import package,Signer
from analysis.prerace.snapshot_contract import validate_package,history_diff,B
from analysis.prerace.term_contract import TermError,digest,read_json
from analysis.prerace.generation_store import GenerationStore
from analysis.prerace.notices import NoticeJournal,verify_latest
from analysis.prerace.prediction_inputs import target_entries

class Foundation(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(prefix='prerace-contract-');self.root=Path(self.tmp.name);self.assets=self.root/'assets';self.assets.mkdir();self.p=package(self.assets);self.signer=Signer(self.root);self.notice,self.index,self.event,self.ix,self.es=self.signer.notice(self.p);self.store_root=self.root/'store';self.store_root.mkdir(mode=0o700);self.store=GenerationStore(self.store_root);self.scope={'kind':'current_inputs','from':'2026-12-05','to':'2026-12-05','max_rows':100}
 def tearDown(self):self.tmp.cleanup()
 def accept(self,p=None,n=None,**kw):return self.store.accept(p or self.p,n or self.notice,self.assets,scope=self.scope,**kw)
 def test_full_schema(self):self.assertEqual(validate_package(self.p,self.assets)['counts'],{t:6 for t in B})
 def test_invalid_inputs(self):
  mutations=[lambda p:p['tables']['race_entry'][0].pop('player_name'),lambda p:p['tables']['race_entry'][0].update(token='ARTIFICIAL'),lambda p:p['tables']['race_entry'].append(p['tables']['race_entry'][0]),lambda p:p['tables']['race_entry'][0].update(lane_number='1'),lambda p:p['tables']['race_entry'][0].update(race_code=None),lambda p:p['tables']['player_stats'][0].update(national_win_rate=6.5),lambda p:p['tables']['player_stats'][0].update(national_win_rate='6.500000000'),lambda p:p['tables']['player_stats'].pop(),lambda p:p['tables']['race_entry'][0].update(race_date='2026-12-04'),lambda p:p['races'][0].update(venue='TDA'),lambda p:p.update(captured_at='2026-12-05T09:00:00+09:00')]
  for i,fn in enumerate(mutations):
   with self.subTest(case=i):
    p=copy.deepcopy(self.p);fn(p)
    with self.assertRaises((TermError,ValueError,TypeError)):validate_package(p,self.assets)
 def test_cancelled_empty(self):
  self.p['races'][0]['status']='cancelled';self.p['tables']={t:[]for t in B};validate_package(self.p,self.assets)
 def test_withdrawal_preserved(self):
  self.p['races'][0]['withdrawn_lanes']=[6];pid=self.p['tables']['race_entry'][-1]['player_id']
  for t,k,v in [('race_entry','lane_number',6),('player_stats','player_id',pid),('engine_specs','motor_number',6)]:self.p['tables'][t]=[x for x in self.p['tables'][t]if x[k]!=v]
  validate_package(self.p,self.assets)
  with self.assertRaises(TermError):target_entries(self.p,'20261205KRY01','official-effective')
 def test_term_separation(self):
  self.assertEqual(target_entries(self.p,'20261205KRY01','official-effective')[1]['manifest']['term_info'],'2604');self.assertEqual(target_entries(self.p,'20261205KRY01','legacy-replay')[1]['manifest']['term_info'],'2610');self.p['term_datasets']=self.p['term_datasets'][:1];target_entries(self.p,'20261205KRY01','official-effective')
 def test_missing_primary(self):
  self.p['tables']['player_stats'][0]['national_win_rate']=None
  with self.assertRaises(TermError):target_entries(self.p,'20261205KRY01','official-effective')
 def test_generation_duplicate_and_pin(self):
  d=self.accept();self.assertEqual(self.store.pin(d['generation_id']),self.p);self.assertEqual(self.accept()['status'],'duplicate_ignored')
 def test_correction_new_generation_old_preserved(self):
  old=self.accept();p=copy.deepcopy(self.p);p['event_id']='f'*32;p['source_snapshot_id']='new';p['tables']['player_stats'][0]['national_win_rate']='6.51';n,*_=self.signer.notice(p,2);new=self.accept(p,n);self.assertNotEqual(old['generation_id'],new['generation_id']);self.assertEqual(self.store.pin(old['generation_id']),self.p)
 def test_same_event_different_content(self):
  self.accept();p=copy.deepcopy(self.p);p['tables']['player_stats'][0]['national_win_rate']='6.51';n,*_=self.signer.notice(p,2)
  with self.assertRaises(TermError):self.accept(p,n)
 def test_stage_failure_holds(self):
  def fail(stage):raise RuntimeError('ARTIFICIAL interruption')
  with self.assertRaises(RuntimeError):self.accept(fault=fail)
  self.assertEqual(len(self.store.pending()),1)
  with self.assertRaises(TermError):self.accept()
 def test_renamed_failure_manual_reconcile(self):
  def fail(stage):
   if stage=='renamed':raise RuntimeError('ARTIFICIAL response loss')
  with self.assertRaises(RuntimeError):self.accept(fault=fail)
  self.assertEqual(list((self.store.root/'receipts').glob('*')),[]);key=self.store.pending()[0][:-5];a=read_json(self.store.root/'attempts'/(key+'.json'));self.store.resolve(key,{'attempt_sha256':digest(a),'action':'accept_verified_final','operator':'ARTIFICIAL operator'});self.assertEqual(self.store.pin(digest(self.p)),self.p)
 def test_lock(self):
  with open(self.store.lock,'r')as f:
   fcntl.flock(f,fcntl.LOCK_EX)
   with self.assertRaises(BlockingIOError):self.accept()
 def test_scope_and_budget(self):
  for key,value in [('to','2026-12-04'),('max_rows',1)]:
   old=self.scope[key];self.scope[key]=value
   with self.assertRaises(TermError):self.accept()
   self.scope[key]=old
 def test_wrong_notice_binding(self):
  self.p['source_snapshot_id']='different'
  with self.assertRaises(TermError):self.accept()
 def test_failed_latest_blocks_old_success(self):
  journal=NoticeJournal(self.store.root/'notices');kw={'index_signature':self.ix,'event_signature':self.es,'trust':self.signer.trust,'now':datetime.fromisoformat(self.p['as_of'])};journal.observe(self.index,self.event,**kw);failed={**self.event,'sequence':2,'event_id':'e'*32,'state':'failed'};idx={**self.index,'sequence':2,'event_id':'e'*32,'state':'failed','event_sha256':digest(failed)};es=self.signer.sign(failed,'failed-event');ix=self.signer.sign(idx,'failed-index')
  with self.assertRaises(TermError):journal.observe(idx,failed,index_signature=ix,event_signature=es,trust=self.signer.trust,now=kw['now'])
  with self.assertRaises(TermError):journal.observe(self.index,self.event,**kw)
  with self.assertRaises(TermError):journal.assert_clear()
 def test_notice_signature_and_freshness(self):
  for idx,now in [({**self.index,'event_id':'a'*32},datetime.fromisoformat(self.p['as_of'])),(self.index,datetime.fromisoformat(self.p['as_of'])+timedelta(hours=1))]:
   with self.assertRaises(TermError):verify_latest(idx,self.event,index_signature=self.ix,event_signature=self.es,trust=self.signer.trust,now=now)
 def test_legacy_signed_completion_compatibility(self):
  now=datetime.fromisoformat(self.p['as_of']);event={'format':'dashboard-acquisition-completion/v1','status':'success','exit_code':0,'tables':{t:'success'for t in ['race_master','race_result_detail','race_payouts']},'event_id':'c'*32,'producer':self.signer.trust['producer'],'covers_through':'2026-12-04','finished_at':int(now.timestamp())-1};raw=json.dumps(event,indent=2).encode();event_sig=self.signer.sign(event,'legacy-event','dashboard-acquisition',raw=raw);index={**self.index,'state':'historical_results_ready','scope':{'from':'2026-12-04','to':'2026-12-04'},'event_id':event['event_id'],'event_sha256':__import__('hashlib').sha256(raw).hexdigest()};ix=self.signer.sign(index,'legacy-index');notice=verify_latest(index,event,index_signature=ix,event_signature=event_sig,trust=self.signer.trust,now=now,event_bytes=raw);self.assertEqual(notice.state,'historical_results_ready')
 def test_failed_notice_blocks_generation_use(self):
  done=self.accept();journal=NoticeJournal(self.store.root/'notices');e={**self.event,'sequence':2,'event_id':'e'*32,'state':'failed'};i={**self.index,'sequence':2,'event_id':'e'*32,'state':'failed','event_sha256':digest(e)}
  with self.assertRaises(TermError):journal.observe(i,e,index_signature=self.signer.sign(i,'failure-i'),event_signature=self.signer.sign(e,'failure-e'),trust=self.signer.trust,now=datetime.fromisoformat(self.p['as_of']))
  with self.assertRaises(TermError):self.store.pin(done['generation_id'])
 def test_wrong_target_notice(self):
  p=copy.deepcopy(self.p);p['scope']={'from':'2026-12-04','to':'2026-12-04'};n,*_=self.signer.notice(p,2)
  with self.assertRaises(TermError):self.accept(n=n)
 def test_store_refuses_legacy_root(self):
  # Check refusal before any child directory or lock is created.
  with self.assertRaises(TermError):GenerationStore(Path.home()/'boatrace-dashboard')
 def test_read_cursor_escape_and_write_rejected(self):
  from analysis.prerace.local_database import ReadCursor
  cursor=ReadCursor(None,None)
  for name in ['executemany','callproc','copy_expert','connection']:
   with self.assertRaises(TermError):getattr(cursor,name)
  for query in ['INSERT INTO x VALUES (1)','SELECT 1; SELECT 2',"SELECT set_config('transaction_read_only','off',true)","SELECT nextval('x')"]:
   with self.assertRaises(TermError):cursor.execute(query)
 def test_local_configuration_fail_closed(self):
  from analysis.prerace.local_database import validate_config
  import secrets
  root=Path('/tmp')/('prerace-integration-'+secrets.token_hex(6));root.mkdir(mode=0o700);sock=root/'socket';sock.mkdir(mode=0o700)
  try:
   cfg={'format':'boatrace-prerace-local-db/v1','mode':'isolated-fixture','socket_dir':str(sock),'port':25489,'database':'prerace_fixture','user':'fixture_admin','data_directory':str(root/'pgdata'),'state_roots':[],'legacy_root':None,'max_snapshot_age_seconds':300};validate_config(cfg)
   for key,value in [('database','devdb'),('port',5432),('port',True),('socket_dir','192.168.0.208'),('max_snapshot_age_seconds',0),('max_snapshot_age_seconds',3601),('mode','automatic')]:
    changed={**cfg,key:value}
    with self.assertRaises(TermError):validate_config(changed)
  finally:sock.rmdir();root.rmdir()
 def history(self):return package(self.assets,target='2026-12-04',kind='history_b',asof=datetime.fromisoformat('2026-12-05T08:00:00+09:00'))
 def test_history_add_repeat_late(self):
  p=self.history();self.assertEqual(sum(x['insert']for x in history_diff(p,{t:[]for t in B}).values()),18);self.assertEqual(sum(x['insert']for x in history_diff(p,p['tables']).values()),0);base=copy.deepcopy(p['tables']);base['player_stats'].pop();self.assertEqual(history_diff(p,base)['player_stats']['insert'],1)
 def test_history_unsafe_baselines(self):
  p=self.history()
  for mode in ['changed','extra','orphan','date']:
   with self.subTest(mode=mode):
    base=copy.deepcopy(p['tables']);src=copy.deepcopy(p)
    if mode=='changed':base['player_stats'][0]['national_win_rate']='1.00'
    if mode=='extra':src['tables']['player_stats'].pop()
    if mode=='orphan':base['race_entry']=[]
    if mode=='date':base['race_entry'][0]['race_date']='2026-12-03'
    with self.assertRaises(TermError):history_diff(src,base)
 def test_primary_formula_verbatim(self):
  root=Path(__file__).resolve().parents[3];old=subprocess.check_output(['git','show','c868dc8387473b4acc265407f5b1bbbab953dfd3:public/calc_scores.php'],cwd=root,text=True);new=(root/'common/primary_score_calculator.php').read_text();body=old[old.index('$results = [];'):old.index('// ------------------------------------------------------------\n// 5.',old.index('$results = [];'))].strip();self.assertIn(body,new)

if __name__=='__main__':unittest.main()
