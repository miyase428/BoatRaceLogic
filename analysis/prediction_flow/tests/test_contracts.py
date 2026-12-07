import copy,json,tempfile,unittest
from pathlib import Path
from datetime import datetime,timedelta
from analysis.prerace.tests.input_fixtures import package
from analysis.prerace.term_contract import TermError,digest,read_json
from analysis.prediction_flow.exhibition import validate_exhibition,ExhibitionStore
from analysis.prediction_flow.results import envelope,MockUbuntu,validate_result
from analysis.prediction_flow.storage import ArtifactStore
from analysis.prediction_flow.recipe import task_key

class FlowContracts(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(prefix='flow-contract-');self.root=Path(self.tmp.name);self.b=package(self.root);self.rows=[{'lane_number':x['lane_number'],'player_id':x['player_id'],'entry_course':x['lane_number'],'observed_at':'2026-12-05T08:00:00+09:00','nonpublic_fields':[],'exhibition_time':'6.75','start_timing':'0.15','lap_time':'36.2','around_time':'5.5','straight_time':'7.4'}for x in self.b['tables']['race_entry']];self.ex={'format':'boatrace-exhibition-input/v1','event_id':'e'*32,'source_snapshot_id':'ARTIFICIAL-EX','b_generation':digest(self.b),'race_code':'20261205KRY01','captured_at':'2026-12-05T08:00:00+09:00','as_of':'2026-12-05T08:00:01+09:00','deadline_at':'2026-12-05T18:00:00+09:00','phase':'before_deadline','rows':self.rows,'venue_average':None};p=self.root/'mock';p.mkdir(mode=0o700);self.store=MockUbuntu(p)
 def tearDown(self):self.tmp.cleanup()
 def packet(self,ex=None,seq=1):return envelope(b=self.b,ex=ex,kind='post_core'if ex else'pre_basic',result={'race_code':'20261205KRY01','number':.123,'missing':None},models={'ARTIFICIAL':'a'*64},term={'mode':'legacy-replay','training_policy_verified':False},sequence=seq,historical_sha256='1'*64,recipe_sha256='2'*64,model_versions={'ARTIFICIAL':'fixture-v1'},executed_at='2026-12-05T08:00:02+09:00',as_of='2026-12-05T08:00:01+09:00')
 def test_exhibition_valid(self):self.assertEqual(validate_exhibition(self.ex,self.b)['active_boats'],6)
 def test_null_is_kept(self):
  self.rows[0]['straight_time']=None;self.rows[0]['nonpublic_fields']=['straight_time'];validate_exhibition(self.ex,self.b);self.assertIsNone(self.rows[0]['straight_time'])
 def test_exhibition_invalid(self):
  actions=[lambda e:e.update(b_generation='0'*64),lambda e:e.update(deadline_at='2026-12-05T19:00:00+09:00'),lambda e:e['rows'][0].update(player_id='wrong'),lambda e:e['rows'][0].update(entry_course=2),lambda e:e['rows'][0].update(straight_time=0),lambda e:e['rows'][0].update(nonpublic_fields=['straight_time']),lambda e:e['rows'].pop(),lambda e:e.update(as_of='2026-12-05T19:00:00+09:00'),lambda e:e.update(captured_at='2026-12-05T09:00:00+09:00')]
  for i,action in enumerate(actions):
   with self.subTest(i=i):
    ex=copy.deepcopy(self.ex);action(ex)
    with self.assertRaises(TermError):validate_exhibition(ex,self.b)
 def test_postdeadline_reference_explicit(self):
  self.ex['as_of']='2026-12-05T19:00:00+09:00';self.ex['phase']='postdeadline_reference';validate_exhibition(self.ex,self.b)
 def test_return_duplicate_and_restart(self):
  p=self.packet();first=self.store.receive(p);same=MockUbuntu(self.store.root).receive(p);self.assertEqual(same['status'],'duplicate');self.assertEqual(self.store.get(first['sha256']),p)
 def test_return_correction_preserves_old(self):
  a=self.packet();one=self.store.receive(a);b=self.packet(seq=2);b['b_generation']='b'*64;b['input_hash']=digest({'b':b['b_generation'],'ex':None,'historical':b['historical_sha256'],'recipe':b['recipe_sha256']});two=self.store.receive(b);self.assertNotEqual(one['sha256'],two['sha256']);self.assertEqual(self.store.get(one['sha256']),a)
 def test_old_result_no_overwrite(self):
  self.store.receive(self.packet(seq=2))
  with self.assertRaises(TermError):self.store.receive(self.packet())
 def test_conflicting_same_sequence(self):
  self.store.receive(self.packet());changed=self.packet();changed['result']['number']='0.5'
  with self.assertRaises(TermError):self.store.receive(changed)
 def test_uncertain_transfer_blocks(self):
  p=self.packet()
  def fail(phase):
   if phase=='renamed':raise RuntimeError('ARTIFICIAL acknowledgement loss')
  with self.assertRaises(RuntimeError):self.store.receive(p,fault=fail)
  with self.assertRaises(TermError):self.store.receive(p)
  key=digest(p);attempt=read_json(self.store.root/'attempts'/(key+'.json'));self.store.reconcile_final(key,digest(attempt),validate_result);self.assertEqual(self.store.receive(p)['status'],'duplicate')
 def test_partial_staging_not_published(self):
  def fail(phase):raise RuntimeError('ARTIFICIAL disconnect')
  with self.assertRaises(RuntimeError):self.store.receive(self.packet(),fault=fail)
  self.assertEqual(list((self.store.root/'objects').glob('*')),[]);self.assertEqual(len(self.store.pending()),1)
 def test_formal_result_forbidden(self):
  p=self.packet();p['formal_eligible']=True
  with self.assertRaises(TermError):self.store.receive(p)
 def test_exhibition_in_pre_forbidden(self):
  p=self.packet();p['exhibition_generation']='e'*64
  with self.assertRaises(TermError):self.store.receive(p)
 def test_finish_after_deadline_forbidden(self):
  p=self.packet();p['executed_at']='2026-12-05T18:00:01+09:00'
  with self.assertRaises(TermError):self.store.receive(p)
 def test_decimal_encoding_no_null_coercion(self):
  p=self.packet();self.assertEqual(p['result']['number'],'0.123');self.assertIsNone(p['result']['missing'])
 def test_exported_snapshot_not_duplicate_identity(self):self.assertEqual(task_key({'a':1,'exported_snapshot':'old'}),task_key({'a':1,'exported_snapshot':'new'}))
 def test_new_input_changes_task_identity(self):self.assertNotEqual(task_key({'generation':'a'}),task_key({'generation':'b'}))
 def fixture_flow(self):
  from analysis.prerace.tests.input_fixtures import Signer
  from analysis.prediction_flow.orchestrator import Orchestrator,FixtureLatest
  def directory(name):p=self.root/name;p.mkdir(mode=0o700);return p
  packets={};signers={};now=datetime.fromisoformat('2026-12-05T08:00:01+09:00')
  for role,state in [('historical','historical_results_ready'),('prediction','prediction_inputs_ready')]:
   obj=self.b if role=='prediction'else{'as_of':self.b['as_of'],'scope':{'from':'2026-12-04','to':'2026-12-04'},'event_id':self.b['event_id'],'source_snapshot_id':self.b['source_snapshot_id']}
   signer=Signer(directory('signer-'+role));signer.trust['producer']='fixture-'+role;_,index,event,ix,es=signer.notice(obj,state=state,now=now);packets[role]={'index':index,'event':event,'index_signature':ix,'event_signature':es,'trust':signer.trust};signers[role]=signer
  cfg=self.root/'db.json';cfg.write_text(json.dumps({'mode':'isolated-fixture','max_snapshot_age_seconds':300}));settings=self.root/'runtime.json';settings.write_text('{}');latest=FixtureLatest(packets,lambda:now);flow=Orchestrator(root=directory('flow'),db_config=cfg,input_store=directory('inputs'),assets=self.root,runtime_settings=settings,latest=latest,receiver=self.store,clock=lambda:now)
  return flow,latest,signers
 def resign(self,packet,signer):
  packet['index']['event_sha256']=digest(packet['event']);packet['event_signature']=signer.sign(packet['event'],'updated-event');packet['index_signature']=signer.sign(packet['index'],'updated-index')
 def test_both_ready(self):
  flow,latest,_=self.fixture_flow();self.assertEqual(flow.pair(self.b).state,'prediction_inputs_ready')
 def test_upstream_unavailable_stops(self):
  flow,latest,_=self.fixture_flow();latest.available=False
  with self.assertRaises(TermError):flow.pair(self.b)
 def test_latest_failed_not_hidden_by_other_success(self):
  flow,latest,signers=self.fixture_flow();flow.pair(self.b);packet=latest.packets['historical'];old=copy.deepcopy(packet)
  for obj in [packet['event'],packet['index']]:obj['state']='failed';obj['sequence']=2
  self.resign(packet,signers['historical'])
  with self.assertRaises(TermError):flow.pair(self.b)
  latest.packets['historical']=old
  with self.assertRaises(TermError):flow.pair(self.b)
 def test_wrong_history_scope(self):
  flow,latest,signers=self.fixture_flow();packet=latest.packets['historical']
  for obj in [packet['event'],packet['index']]:obj['scope']={'from':'2026-12-03','to':'2026-12-03'}
  self.resign(packet,signers['historical'])
  with self.assertRaises(TermError):flow.pair(self.b)
 def test_event_pair_mismatch(self):
  flow,latest,signers=self.fixture_flow();packet=latest.packets['historical']
  for obj in [packet['event'],packet['index']]:obj['event_id']='f'*32
  self.resign(packet,signers['historical'])
  with self.assertRaises(TermError):flow.pair(self.b)
 def test_commit_pending_stops(self):
  flow,_,_=self.fixture_flow();(flow.root/'state/commit-pending.json').write_text('{}')
  with self.assertRaises(TermError):flow.pair(self.b)
 def test_generation_pending_stops(self):
  flow,_,_=self.fixture_flow();(flow.store.root/'attempts'/('c'*64+'.json')).write_text('{}')
  with self.assertRaises(TermError):flow.pair(self.b)
 def test_interrupted_job_requires_review(self):
  flow,_,_=self.fixture_flow();(flow.root/'attempts'/('c'*64+'.json')).write_text('{}')
  with self.assertRaises(TermError):flow._pending_jobs()
 def test_stale_latest_stops(self):
  flow,latest,_=self.fixture_flow();latest.clock=lambda:datetime.fromisoformat('2026-12-05T09:00:01+09:00')
  with self.assertRaises(TermError):flow.pair(self.b)
 def test_bad_model_hash_rejected(self):
  p=self.packet();p['models']['ARTIFICIAL']='bad'
  with self.assertRaises(TermError):self.store.receive(p)
 def test_result_history_recipe_provenance_required(self):
  p=self.packet();del p['historical_sha256']
  with self.assertRaises(TermError):self.store.receive(p)


 def test_file_latest_preserves_signed_raw_bytes(self):
  from analysis.prediction_flow.cli import FileFixtureLatest
  from analysis.prerace.tests.input_fixtures import Signer
  from analysis.prerace.notices import NoticeJournal
  import hashlib
  folder=self.root/'raw';folder.mkdir(mode=0o700);signer=Signer(folder);_,index,event,_,_=signer.notice(self.b,now=datetime.fromisoformat('2026-12-05T08:00:01+09:00'));raw=json.dumps(event,indent=2).encode();es=signer.sign(event,'pretty-event',raw=raw);index['event_sha256']=hashlib.sha256(raw).hexdigest();iraw=json.dumps(index,indent=2).encode();ix=signer.sign(index,'pretty-index',raw=iraw);trust=folder/'trust.json';trust.write_text(json.dumps(signer.trust));journal=self.root/'journal';journal.mkdir(mode=0o700);source=FileFixtureLatest({'prediction':{'index':str(folder/'pretty-index.json'),'event':str(folder/'pretty-event.json'),'index_signature':str(ix),'event_signature':str(es),'trust':str(trust)}},lambda:datetime.fromisoformat('2026-12-05T08:00:01+09:00'));self.assertEqual(source.refresh(NoticeJournal(journal))['prediction'].package_sha256,digest(self.b))

 def test_return_input_hash_binding(self):
  p=self.packet();p['b_generation']='0'*64
  with self.assertRaises(TermError):self.store.receive(p)
 def test_raw_float_result_not_adopted(self):
  p=self.packet();p['result']['number']=.123
  with self.assertRaises(TermError):self.store.receive(p)

 def test_worker_recipe_mismatch_stops_before_db(self):
  import subprocess
  req=self.root/'bad-request.json';req.write_text(json.dumps({'recipe_sha256':'0'*64}));root=Path(__file__).resolve().parents[3];q=subprocess.run(['python3','-B','-m','analysis.prediction_flow.worker','--request',str(req)],cwd=root,capture_output=True,text=True,timeout=10);self.assertNotEqual(q.returncode,0);self.assertIn('FLOW_RECIPE_CHANGED',q.stderr)
 def test_model_bytes_mismatch_rejected_before_load(self):
  from unittest.mock import patch
  from analysis.prediction_flow.post_runtime import checked_models
  root=self.root/'model-test';(root/'config').mkdir(parents=True);(root/'config/hashes.json').write_text(json.dumps({'models':{'fixture.joblib':'0'*64}}));(root/'fixture.joblib').write_bytes(b'ARTIFICIAL NOT A MODEL')
  with patch('analysis.prediction_flow.post_runtime.ROOT',root):
   with self.assertRaises(TermError):checked_models('config/hashes.json')
 def test_private_cli_plan_required_before_db(self):
  import subprocess
  plan=self.root/'unsafe-plan.json';plan.write_text('{}');plan.chmod(0o644);root=Path(__file__).resolve().parents[3];q=subprocess.run(['python3','-B','-m','analysis.prediction_flow.cli','--preparation-only','--mode','morning','--fixture-plan',str(plan)],cwd=root,capture_output=True,text=True,timeout=10);self.assertNotEqual(q.returncode,0);self.assertIn('PRIVATE_FIXTURE_PLAN_REQUIRED',q.stderr)

 def test_cache_hash_checked_before_reuse(self):
  from analysis.prediction_flow.runner import WorkerRunner
  from analysis.prerace.generation_store import write_new
  root=self.root/'cache';root.mkdir(mode=0o700);settings=self.root/'settings.json';settings.write_text('{}');runner=WorkerRunner(root,settings);req={'fixture':True};key=task_key(req);value={'status':'ok','output':{},'metrics':{}};write_new(root/(key+'.json'),value);write_new(root/(key+'.cache-receipt.json'),{'task_id':key,'result_sha256':digest(value)});self.assertEqual(runner.run(req),value);(root/(key+'.json')).write_text('{"status":"tampered"}')
  with self.assertRaises(TermError):runner.run(req)
 def test_cache_without_receipt_holds(self):
  from analysis.prediction_flow.runner import WorkerRunner
  root=self.root/'cache';root.mkdir(mode=0o700);settings=self.root/'settings.json';settings.write_text('{}');req={'fixture':True};(root/(task_key(req)+'.json')).write_text('{}')
  with self.assertRaises(TermError):WorkerRunner(root,settings).run(req)

if __name__=='__main__':unittest.main()
