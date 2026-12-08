"""Cross-repository, authenticated AF_UNIX fixtures. No real DB/SSH/HTTP."""
import base64,copy,hashlib,json,os,socket,struct,tempfile,unittest
from pathlib import Path
from datetime import datetime,timedelta,date
from contextlib import contextmanager
from analysis.bridge_adapters.transport import ChallengeChannel,UnixFixtureTransport,DisabledSSHTransport,strict,read_frame,send_frame,unb64
from analysis.bridge_adapters.delivery import LatestDelivery,ReturnDelivery,verify_readiness_pair
from analysis.bridge_adapters.delegation import historical_plan,verify_committed_receipts,DisabledHistoricalExecutor,history_windows,history_overlay_plan
from analysis.bridge_adapters.tests.unix_fixture import UnixBridgeFixture,load_producer
from analysis.prerace.tests.input_fixtures import Signer,package
from analysis.prerace.notices import NoticeJournal
from analysis.prerace.term_contract import TermError,canonical,digest
from analysis.prediction_flow.results import envelope

ROOT=Path(__file__).resolve().parents[3]
SOURCE=os.environ.get('BOATRACE_BRIDGE_PRODUCER_SOURCE')

class FixtureSource:
 def __init__(self,p):self.p=p;self.entered=False;self.snapshot_count=0
 @contextmanager
 def readonly_snapshot(self):
  if self.entered:raise AssertionError('nested snapshot')
  self.entered=True;self.snapshot_count+=1
  try:yield
  finally:self.entered=False
 def fetch_table(self,t,*_):
  assert self.entered;return copy.deepcopy(self.p['tables'][t])
 def fetch_racer_results(self,term):
  assert self.entered;return copy.deepcopy(next(x['rows']for x in self.p['term_datasets']if x['manifest']['term_info']==term))

class BridgeIntegration(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  if not SOURCE:raise unittest.SkipTest('explicit pinned producer source required')
  pins=json.loads((ROOT/'config/ubuntu_bridge_source.json').read_text())
  cls.receiver_type=load_producer(SOURCE,pins['files'])
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix='bridge-fixture-');self.root=Path(self.temp.name);self.root.chmod(0o700)
  self.signer=Signer(self.root);self.now=datetime.fromisoformat('2026-12-08T08:00:02+09:00');self.clock=lambda:self.now
  self.assets=self.root/'assets';self.assets.mkdir(mode=0o700);self.original=package(self.assets,target='2026-12-08')
  from step7_bridge.snapshot import export_prerace
  self.source=FixtureSource(self.original)
  catalog={'format':'boatrace-observed-race-catalog/v1','captured_at':self.original['captured_at'],'as_of':self.original['as_of'],'source_reference':'ARTIFICIAL','races':self.original['races']}
  self.b=export_prerace(self.source,kind='current_inputs',lower='2026-12-08',upper='2026-12-08',catalog=catalog,term_manifests=[x['manifest']for x in self.original['term_datasets']],event_id=self.original['event_id'],term_asset_root=self.assets)['package']
  from step7_bridge.notices import NoticeProducer
  self.producer=NoticeProducer(self.root/'producer',producer=self.signer.trust['producer'],epoch=self.signer.trust['epoch'],identity=self.signer.trust['identity'],signing_key=self.signer.key,fixture=True)
  self.producer.publish(state='prediction_inputs_ready',scope=self.b['scope'],source_snapshot_id=self.b['source_snapshot_id'],package_sha256=digest(self.b),event_id=self.b['event_id'],finished_at=self.now-timedelta(seconds=1),issued_at=self.now)
  self.streams={'prediction':{'root':self.producer.root,'package':self.b}}
  self.receiver=self.receiver_type(self.root/'ubuntu-receiver')
  self.peer=UnixBridgeFixture(self.root,signer=self.signer,clock=self.clock,streams=self.streams,receiver=self.receiver)
  self.peer.__enter__()
  self.channel=self.new_channel('channel')
  self.latest=LatestDelivery(self.channel,trust_by_stream={'prediction':self.signer.trust},root=self.root/'delivery',clock=self.clock)
  (self.root/'journal').mkdir(mode=0o700)
  self.journal=NoticeJournal(self.root/'journal')
 def tearDown(self):
  try:self.peer.__exit__(None,None,None)
  finally:self.temp.cleanup()
 def new_channel(self,name):
  t={k:v for k,v in self.signer.trust.items()if k not in ('fixture','max_age_seconds')};t['max_age_seconds']=30
  return ChallengeChannel(root=self.root/name,transport=UnixFixtureTransport(self.peer.path),trust=t,clock=self.clock)
 def result(self,seq=1):
  code=self.b['races'][0]['race_code']
  return envelope(b=self.b,ex=None,kind='pre_basic',result={'race_code':code,'origin':'ARTIFICIAL consumer','rate':'0.25'},models={'fixture':'a'*64},term={'mode':'legacy-replay','training_policy_verified':False},sequence=seq,executed_at=self.now.isoformat(),as_of=self.b['as_of'],historical_sha256='1'*64,recipe_sha256='2'*64,model_versions={'fixture':'ARTIFICIAL-only'})
 def test_producer_consumer_receiver(self):
  n=self.latest.refresh(self.journal)['prediction'];self.assertEqual(n.package_sha256,digest(self.b))
  self.assertEqual(self.source.snapshot_count,1)
  from analysis.prerace.snapshot_contract import validate_package
  validate_package(self.latest.packages['prediction'],self.assets)
  out=ReturnDelivery(self.channel,self.root/'outbox');p=self.result();ack=out.receive(p)
  self.assertEqual(ack['status'],'accepted');self.assertEqual(out.receive(p)['status'],'duplicate');self.assertEqual(out.get(digest(p)),p)
  obj=self.receiver.store.root/'objects'/digest(p)/'payload.json';self.assertEqual(json.loads(obj.read_text()),p)
  self.assertFalse(p['formal_eligible'])
 def test_actual_receiver_duplicate_from_new_sender(self):
  p=self.result();ReturnDelivery(self.channel,self.root/'outbox').receive(p)
  self.assertEqual(ReturnDelivery(self.new_channel('another-channel'),self.root/'another-outbox').receive(p)['status'],'duplicate')
 def test_latest_failure_supersedes_old_success(self):
  self.latest.refresh(self.journal)
  self.producer.publish(state='failed',scope=self.b['scope'],source_snapshot_id=self.b['source_snapshot_id'],package_sha256=digest(self.b),event_id='b'*32,finished_at=self.now-timedelta(seconds=1),issued_at=self.now)
  with self.assertRaisesRegex(TermError,'LATEST_ATTEMPT_FAILED'):self.latest.refresh(self.journal)
  self.assertEqual(self.latest.packages,{})
  records=list((self.journal.root/'prediction').glob('notice-*.json'))
  self.assertEqual(max((json.loads(x.read_text())for x in records),key=lambda x:x['sequence'])['state'],'failed')
 def test_windows_downtime_refreshes_latest_failure(self):
  self.producer.publish(state='failed',scope=self.b['scope'],source_snapshot_id=self.b['source_snapshot_id'],package_sha256=digest(self.b),event_id='c'*32,finished_at=self.now-timedelta(seconds=1),issued_at=self.now)
  with self.assertRaisesRegex(TermError,'LATEST_ATTEMPT_FAILED'):self.latest.refresh(NoticeJournal(self.journal.root))
 def test_fresh_challenge_rejects_mismatch(self):
  self.peer.mutate=lambda body,payload:body.update(challenge='0'*64)
  with self.assertRaisesRegex(TermError,'CHALLENGE_BINDING'):self.latest.refresh(self.journal)
  self.assertEqual(len(self.channel.pending()),1)
 def test_epoch_mismatch(self):
  self.peer.mutate=lambda body,payload:body.update(epoch='wrong-epoch')
  with self.assertRaisesRegex(TermError,'PRODUCER_OR_EPOCH'):self.latest.refresh(self.journal)
 def test_expired_transport_reply(self):
  self.peer.mutate=lambda body,payload:body.update(issued_at=(self.now-timedelta(seconds=60)).isoformat(),expires_at=(self.now-timedelta(seconds=40)).isoformat())
  with self.assertRaisesRegex(TermError,'RESPONSE_STALE'):self.latest.refresh(self.journal)
 def test_notice_expired_even_with_fresh_transport(self):
  self.now+=timedelta(seconds=301)
  with self.assertRaisesRegex(TermError,'STALE_LATEST_INDEX'):self.latest.refresh(self.journal)
 def test_package_changed(self):
  bad=copy.deepcopy(self.b);bad['tables']['race_entry'][0]['player_name']='changed'
  def mutate(body,payload):
   payload['files']['package']=base64.b64encode(canonical(bad)).decode();body['payload_sha256']=digest(payload)
  self.peer.mutate=mutate
  with self.assertRaisesRegex(TermError,'PACKAGE_HASH'):self.latest.refresh(self.journal)
 def test_signature_changed(self):
  p=self.producer.root/'latest-index.json.sig';p.write_bytes(b'INVALID ARTIFICIAL SIGNATURE')
  with self.assertRaisesRegex(TermError,'SIGNATURE_MISMATCH'):self.latest.refresh(self.journal)
 def test_stream_replay_highwater_persists(self):
  self.latest.refresh(self.journal)
  from step7_bridge.common import write_new_json
  # Copying old sequence under a new event is independently rejected by signed binding.
  self.producer.publish(state='prediction_inputs_ready',scope=self.b['scope'],source_snapshot_id=self.b['source_snapshot_id'],package_sha256=digest(self.b),event_id=self.b['event_id'],finished_at=self.now-timedelta(seconds=1),issued_at=self.now)
  self.latest.refresh(self.journal)
  paths=sorted(self.producer.events.glob('*.index.json'))
  oldindex=paths[0];oldevent=Path(str(oldindex).replace('.index.json','.event.json'))
  for src,dst in [(oldindex,'latest-index.json'),(oldevent,'latest-event.json'),(Path(str(oldindex)+'.sig'),'latest-index.json.sig'),(Path(str(oldevent)+'.sig'),'latest-event.json.sig')]:
   (self.producer.root/dst).write_bytes(src.read_bytes())
  with self.assertRaisesRegex(TermError,'REPLAYED_LATEST_SEQUENCE'):self.latest.refresh(NoticeJournal(self.journal.root))
 def test_ack_loss_holds_and_receipt_reconciles(self):
  p=self.result();out=ReturnDelivery(self.channel,self.root/'outbox');self.peer.drop='after_receive'
  with self.assertRaises(TermError):out.receive(p)
  self.assertTrue(self.channel.pending());self.assertTrue(out.store.pending())
  with self.assertRaisesRegex(TermError,'UNRESOLVED_FLOW_ARTIFACT'):out.receive(p)
  restarted=ReturnDelivery(self.new_channel_existing(),out.store.root)
  proof=restarted.reconcile(digest(p));self.assertTrue(proof['object_verified'])
  self.assertEqual(restarted.receive(p)['status'],'duplicate')
 def new_channel_existing(self):
  return ChallengeChannel(root=self.channel.store.root,transport=self.channel.transport,trust=self.channel.trust,clock=self.clock)
 def test_connection_interruption_no_blind_retry(self):
  self.peer.drop='before'
  with self.assertRaises(TermError):self.latest.refresh(self.journal)
  before=len(self.peer.requests)
  with self.assertRaisesRegex(TermError,'PENDING_NO_RETRY'):self.latest.refresh(self.journal)
  self.assertEqual(len(self.peer.requests),before)
 def test_latest_explicit_reconciliation(self):
  self.peer.drop='before'
  with self.assertRaises(TermError):self.latest.refresh(self.journal)
  request=self.channel.pending()[0]
  self.channel.request('latest','prediction',latest_reconciliation=request)
  self.assertEqual(self.channel.pending(),[])
  self.latest.refresh(self.journal)
 def test_missing_receipt_does_not_clear_hold(self):
  self.peer.drop='before';p=self.result();out=ReturnDelivery(self.channel,self.root/'outbox')
  with self.assertRaises(TermError):out.receive(p)
  with self.assertRaisesRegex(TermError,'NOT_PROVEN_NO_RETRY'):out.reconcile(digest(p))
  self.assertTrue(out.store.pending())
 def test_receiver_old_result_rejected(self):
  p=self.result();ReturnDelivery(self.channel,self.root/'outbox').receive(p)
  older=self.result(2);older['as_of']='2026-12-08T07:59:59+09:00'
  with self.assertRaisesRegex(TermError,'RETURN_ACK_BINDING'):ReturnDelivery(self.new_channel('old-channel'),self.root/'old-outbox').receive(older)
  self.assertEqual(len(list((self.receiver.store.root/'receipts').glob('*.json'))),1)
 def test_receiver_rejects_formal(self):
  p=self.result();p['formal_eligible']=True
  with self.assertRaises(TermError):ReturnDelivery(self.channel,self.root/'outbox').receive(p)
  self.assertEqual(self.peer.requests,[])
 def test_duplicate_notice_is_idempotent(self):
  first=self.latest.refresh(self.journal);second=self.latest.refresh(self.journal)
  self.assertEqual(first,second);self.assertEqual(len(list((self.journal.root/'prediction').glob('notice-*.json'))),1)
 def test_socket_permissions(self):
  self.peer.path.chmod(0o666)
  with self.assertRaisesRegex(TermError,'SOCKET_IDENTITY'):self.latest.refresh(self.journal)
 def test_producer_interrupted_publication_holds(self):
  def fail(_):raise RuntimeError('ARTIFICIAL interruption')
  with self.assertRaises(RuntimeError):self.producer.publish(state='failed',scope=self.b['scope'],source_snapshot_id=self.b['source_snapshot_id'],package_sha256=digest(self.b),event_id='d'*32,finished_at=self.now-timedelta(seconds=1),issued_at=self.now,fault=fail)
  with self.assertRaisesRegex(TermError,'UPSTREAM_PRODUCER_PENDING'):self.latest.refresh(self.journal)

 def setup_three_streams(self):
  from step7_bridge.notices import NoticeProducer
  from step7_bridge.readiness import publish_historical_results_ready,publish_prediction_inputs_ready
  from step7_bridge.exhibition import export_exhibition
  completion={'format':'dashboard-acquisition-completion/v1','event_id':self.b['event_id'],'producer':self.signer.trust['producer'],'source_host':'ARTIFICIAL-source','database':'devdb','run_day':'2026-12-08','finished_at':int((self.now-timedelta(seconds=1)).timestamp()),'covers_through':'2026-12-07','status':'success','exit_code':0,'tables':{t:'success'for t in ('race_master','race_result_detail','race_payouts')}}
  path=self.root/'completion.json';path.write_bytes(canonical(completion));path.chmod(0o600)
  sig=self.signer.sign(completion,'completion-proof',namespace='dashboard-acquisition')
  historical=NoticeProducer(self.root/'historical-producer',producer=self.signer.trust['producer'],epoch=self.signer.trust['epoch'],identity=self.signer.trust['identity'],signing_key=self.signer.key,fixture=True)
  original=historical.publish
  historical.publish=lambda **kw:original(**kw,issued_at=self.now)
  publish_historical_results_ready(historical,completion_path=path,signature_path=sig,allowed_signers=self.signer.allowed,allowed_signers_sha256=self.signer.trust['allowed_signers_sha256'],identity=self.signer.trust['identity'])
  packagepath=self.root/'current.json';packagepath.write_bytes(canonical(self.b));packagepath.chmod(0o600)
  original_b=self.producer.publish;self.producer.publish=lambda **kw:original_b(**kw,issued_at=self.now)
  publish_prediction_inputs_ready(self.producer,package_path=packagepath,term_asset_root=self.assets,finished_at=self.now-timedelta(seconds=1))
  code=self.b['races'][0]['race_code'];entries=[x for x in self.b['tables']['race_entry']if x['race_code']==code]
  def exhibition_rows(_code):
   assert self.source.entered
   return [{'lane_number':x['lane_number'],'player_id':x['player_id'],'entry_course':x['lane_number'],'exhibition_time':'6.75','start_timing':'0.15','lap_time':'36.20','around_time':'5.50','straight_time':None}for x in entries]
  self.source.fetch_exhibition=exhibition_rows
  observation={'format':'boatrace-exhibition-observation/v1','race_code':code,'captured_at':'2026-12-08T08:00:01+09:00','as_of':self.now.isoformat(),'deadline_at':self.b['races'][0]['deadline_at'],'phase':'before_deadline','source_snapshot_id':'ARTIFICIAL-ex-snapshot','observed_at_by_lane':{str(x['lane_number']):'2026-12-08T08:00:01+09:00'for x in entries},'nonpublic_fields_by_lane':{str(x['lane_number']):['straight_time']for x in entries},'venue_average':None}
  ex=export_exhibition(self.source,b_package=self.b,observation=observation,event_id='e'*32)['package']
  ep=NoticeProducer(self.root/'exhibition-producer',producer=self.signer.trust['producer'],epoch=self.signer.trust['epoch'],identity=self.signer.trust['identity'],signing_key=self.signer.key,fixture=True)
  # PR3 has no derived exhibition-ready CLI: direct library fixture only.
  ep.publish(state='prediction_inputs_ready',scope=self.b['scope'],source_snapshot_id=ex['source_snapshot_id'],package_sha256=digest(ex),event_id=ex['event_id'],finished_at=self.now,issued_at=self.now)
  self.streams.update(historical={'root':historical.root,'package':completion},exhibition={'root':ep.root,'package':ex})
  self.exproducer=ep
  latest=LatestDelivery(self.channel,trust_by_stream={role:self.signer.trust for role in self.streams},root=self.root/'three-delivery',clock=self.clock)
  return latest,ex
 def test_three_streams_and_real_readiness_gap(self):
  latest,ex=self.setup_three_streams();notices=latest.refresh(self.journal)
  self.assertEqual(set(notices),{'historical','prediction','exhibition'})
  from analysis.prediction_flow.exhibition import validate_exhibition
  validate_exhibition(latest.packages['exhibition'],self.b)
  self.assertTrue(all(x['straight_time']is None for x in latest.packages['exhibition']['rows']))
  with self.assertRaisesRegex(TermError,'STEP7A_B_LINK_REQUIRES_AGREEMENT'):verify_readiness_pair(notices,self.b)
  with self.assertRaisesRegex(TermError,'RELAXATION_NOT_APPROVED'):verify_readiness_pair(notices,self.b,strict_legacy_pair=False)
 def test_exhibition_latest_failure_cannot_be_hidden_by_b_success(self):
  latest,ex=self.setup_three_streams();latest.refresh(self.journal)
  self.exproducer.publish(state='failed',scope=self.b['scope'],source_snapshot_id=ex['source_snapshot_id'],package_sha256=digest(ex),event_id='f'*32,finished_at=self.now,issued_at=self.now)
  with self.assertRaisesRegex(TermError,'LATEST_ATTEMPT_FAILED'):latest.refresh(self.journal)
  self.assertEqual(latest.packages,{})
 def test_cross_repository_schema_identity(self):
  from step7_bridge.contracts import SCHEMA
  from analysis.prerace.snapshot_contract import SCHEMA as local
  self.assertEqual(SCHEMA,local)
 def registration_fixture(self,*,version='v2',switch=False,namespace='boatrace-racer-period-registration',tamper_provenance=False):
  sys=__import__('sys');sys.path.insert(0,str(Path(SOURCE)/'boatrace/scripts/racer_results'))
  from registration_approval import verify_registration_approval
  files={}
  for name,raw in [('artifact',b'ARTIFICIAL opaque archive'),('csv',b'ARTIFICIAL csv'),('manifest',b'{}')]:
   f=self.root/(name+'-registration');f.write_bytes(raw);f.chmod(0o600);files[name]=f
  evidence=self.root/'model-evidence';evidence.mkdir(mode=0o700)
  descriptors={}
  for name,raw in [('model',b'ARTIFICIAL model'),('configuration',b'ARTIFICIAL configuration'),('verification',b'ARTIFICIAL verification'),('path-audit',b'ARTIFICIAL path audit')]:
   path=evidence/name;path.write_bytes(raw);path.chmod(0o600);descriptors[name]={'path':name,'sha256':hashlib.sha256(raw).hexdigest()}
  report={'format':'boatrace-racer-period-model-compatibility/'+version,'file_code':'2610','prediction_term_policy':'official-effective','model_assets_sha256':{'ARTIFICIAL':descriptors['model']['sha256']},'configuration_sha256':descriptors['configuration']['sha256'],'verification_evidence_sha256':descriptors['verification']['sha256'],'evidence_root':str(evidence),'model_assets':{'ARTIFICIAL':descriptors['model']},'configuration':descriptors['configuration'],'verification_evidence':descriptors['verification'],'prediction_path_audit':{**descriptors['path-audit'],'official_effective_verified':True,'max_term_info_references':0},'registration_safe':True,'formal_prediction_switch_authorized':switch,'status':'PASS'}
  rp=self.root/'model-compatibility.json';rp.write_bytes(canonical(report));rp.chmod(0o600)
  provenance_sources={}
  for name in ('recovery_manifest','recovery_sha256sums','handoff_provenance','handoff_source_evidence'):
   path=self.root/(name+'-provenance');path.write_bytes(('ARTIFICIAL '+name).encode());path.chmod(0o600);provenance_sources[name]=path
  provenance={'format':'boatrace-racer-period-provenance-reconciliation/v1','file_code':'2610','archive_sha256':hashlib.sha256(files['artifact'].read_bytes()).hexdigest(),'original_retrieved_at':'2026-12-04T19:38:42+09:00','current_manifest':{'sha256':hashlib.sha256(files['manifest'].read_bytes()).hexdigest(),'retrieved_at':'2026-12-07T10:35:49+09:00','disposition':'superseded_for_acquisition_time_only'},'evidence':{name:{'path':str(path.resolve()),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}for name,path in provenance_sources.items()},'source_authenticity':'ARTIFICIAL fixture only'}
  pp=self.root/'provenance-reconciliation.json';pp.write_bytes(canonical(provenance));pp.chmod(0o600)
  approval={'format':'boatrace-racer-period-registration-approval/v1','action':'REGISTER_OFFICIAL_TERM','file_code':'2610','application_start':'2027-01-01','artifact_sha256':hashlib.sha256(files['artifact'].read_bytes()).hexdigest(),'csv_sha256':hashlib.sha256(files['csv'].read_bytes()).hexdigest(),'manifest_sha256':hashlib.sha256(files['manifest'].read_bytes()).hexdigest(),'model_compatibility_report_sha256':hashlib.sha256(rp.read_bytes()).hexdigest(),'provenance_reconciliation_sha256':hashlib.sha256(pp.read_bytes()).hexdigest(),'approved_at':'2027-01-01T00:00:00+09:00','approved_by':'ARTIFICIAL-fixture'}
  ap=self.root/'registration-approval.json';ap.write_bytes(canonical(approval));ap.chmod(0o600);sig=self.signer.sign(approval,'registration-signature',namespace=namespace)
  if tamper_provenance:provenance_sources['recovery_manifest'].write_bytes(b'ARTIFICIAL changed provenance')
  return verify_registration_approval(file_code='2610',application_start=date(2027,1,1),artifact_path=files['artifact'],csv_path=files['csv'],manifest_path=files['manifest'],approval_path=ap,signature_path=sig,allowed_signers=self.signer.allowed,identity=self.signer.trust['identity'],model_compatibility_report=rp,provenance_reconciliation=pp)
 def test_registration_approval_cannot_activate_model(self):
  proof=self.registration_fixture();self.assertTrue(proof['approved']);self.assertNotIn('formal_prediction_switch_authorized',proof)

 def test_legacy_compatibility_v1_rejected(self):
  sys=__import__('sys');sys.path.insert(0,str(Path(SOURCE)/'boatrace/scripts/racer_results'))
  from registration_approval import RacerPeriodApprovalRequired
  with self.assertRaises(RacerPeriodApprovalRequired):self.registration_fixture(version='v1')
 def test_model_switch_approval_is_not_registration_approval(self):
  sys=__import__('sys');sys.path.insert(0,str(Path(SOURCE)/'boatrace/scripts/racer_results'))
  from registration_approval import RacerPeriodApprovalRequired
  with self.assertRaises(RacerPeriodApprovalRequired):self.registration_fixture(switch=True)
 def test_registration_signature_namespace_separate(self):
  sys=__import__('sys');sys.path.insert(0,str(Path(SOURCE)/'boatrace/scripts/racer_results'))
  from registration_approval import RacerPeriodApprovalRequired
  with self.assertRaises(RacerPeriodApprovalRequired):self.registration_fixture(namespace='boatrace-bridge-transport')
 def test_registration_changed_provenance_source_rejected(self):
  sys=__import__('sys');sys.path.insert(0,str(Path(SOURCE)/'boatrace/scripts/racer_results'))
  from registration_approval import RacerPeriodApprovalRequired
  with self.assertRaises(RacerPeriodApprovalRequired):self.registration_fixture(tamper_provenance=True)
 def test_history_overlay_additions_preserved(self):
  hp=package(self.assets,target='2026-12-07',kind='history_b',asof=self.now)
  empty={t:[]for t in hp['tables']};plan=history_overlay_plan(hp,empty,self.assets)
  self.assertFalse(plan['database_write']);self.assertEqual(plan['diff']['race_entry']['insert'],6)
 def test_history_overlay_changed_stops(self):
  hp=package(self.assets,target='2026-12-07',kind='history_b',asof=self.now);old=copy.deepcopy(hp['tables']);old['race_entry'][0]['player_name']='changed'
  with self.assertRaises(TermError):history_overlay_plan(hp,old,self.assets)
 def test_history_overlay_orphan_stops(self):
  hp=package(self.assets,target='2026-12-07',kind='history_b',asof=self.now);old=copy.deepcopy(hp['tables']);old['race_entry']=[]
  with self.assertRaises(TermError):history_overlay_plan(hp,old,self.assets)

 def test_transport_signature_cannot_be_replaced(self):
  real=self.channel.transport
  class Tampered:
   def exchange(self,q):
    value=strict(real.exchange(q));value['signature']=base64.b64encode(b'ARTIFICIAL invalid signature').decode();return canonical(value)
  self.channel.transport=Tampered()
  with self.assertRaisesRegex(TermError,'SIGNATURE_MISMATCH'):self.latest.refresh(self.journal)
  self.assertTrue(self.channel.pending())
 def test_transport_payload_cannot_be_replaced(self):
  real=self.channel.transport
  class Tampered:
   def exchange(self,q):
    value=strict(real.exchange(q));value['payload']={'tampered':True};return canonical(value)
  self.channel.transport=Tampered()
  with self.assertRaisesRegex(TermError,'PAYLOAD_HASH'):self.latest.refresh(self.journal)
  self.assertTrue(self.channel.pending())

 def test_highwater_shared_across_new_job_journals(self):
  persistent=self.root/'durable-notices'
  first=LatestDelivery(self.channel,trust_by_stream={'prediction':self.signer.trust},root=self.root/'first-job-delivery',clock=self.clock,journal_root=persistent)
  first.refresh(self.journal)
  self.producer.publish(state='failed',scope=self.b['scope'],source_snapshot_id=self.b['source_snapshot_id'],package_sha256=digest(self.b),event_id='b'*32,finished_at=self.now-timedelta(seconds=1),issued_at=self.now)
  with self.assertRaises(TermError):first.refresh(self.journal)
  latest_index=sorted(self.producer.events.glob('*.index.json'))[0];latest_event=Path(str(latest_index).replace('.index.json','.event.json'))
  for src,dst in [(latest_index,'latest-index.json'),(latest_event,'latest-event.json'),(Path(str(latest_index)+'.sig'),'latest-index.json.sig'),(Path(str(latest_event)+'.sig'),'latest-event.json.sig')]:
   (self.producer.root/dst).write_bytes(src.read_bytes())
  newroot=self.root/'new-job-journal';newroot.mkdir(mode=0o700)
  resumed=LatestDelivery(self.channel,trust_by_stream={'prediction':self.signer.trust},root=self.root/'resumed-job-delivery',clock=self.clock,journal_root=persistent)
  with self.assertRaisesRegex(TermError,'REPLAYED_LATEST_SEQUENCE'):resumed.refresh(NoticeJournal(newroot))

class Planning(unittest.TestCase):
 def notice(self):
  from analysis.prerace.notices import VerifiedNotice
  return VerifiedNotice('historical_results_ready','a'*32,{'from':'2026-12-07','to':'2026-12-07'},'ARTIFICIAL-snapshot','b'*64,'ARTIFICIAL',1,True)
 def tables(self):
  code='20261207KRY01';return {'race_master':[{'race_code':code,'race_date':'2026-12-07'}],'race_result_detail':[{'race_code':code,'lane_number':1,'rank':'1'}],'race_payouts':[{'race_code':code,'value':None}]}
 def plan(self,source=None,destination=None,**kwargs):
  return historical_plan(target_day=kwargs.get('day','2026-12-07'),source=source or self.tables(),destination=destination if destination is not None else {t:[]for t in self.tables()},notice=self.notice(),limits={'from':'2026-12-01','to':'2026-12-07','max_days':7,'max_rows_per_day':100},today='2026-12-08',permit_path='/ARTIFICIAL/approved-permit.json')
 def test_insert_plan_uses_existing_entry(self):
  p=self.plan();self.assertEqual(p['state'],'needs_insert');self.assertFalse(p['execution_enabled']);self.assertEqual(p['required_existing_locks'],6)
  self.assertTrue(p['command'][2].endswith('dashboard_execution.py'))
 def test_changed_stops(self):
  d=self.tables();d['race_result_detail'][0]['rank']='2'
  with self.assertRaises(RuntimeError):self.plan(destination=d)
 def test_destination_only_stops(self):
  s=self.tables();s['race_payouts']=[]
  with self.assertRaises(RuntimeError):self.plan(source=s,destination=self.tables())
 def test_today_stops(self):
  with self.assertRaisesRegex(TermError,'DATE_SCOPE'):self.plan(day='2026-12-08')
 def test_idempotent_equal(self):self.assertEqual(self.plan(destination=self.tables())['state'],'verified_equal')
 def test_no_actual_executor(self):
  with self.assertRaises(TermError):DisabledHistoricalExecutor().execute(self.plan())
 def test_dryrun_not_commit(self):
  with self.assertRaises(TermError):verify_committed_receipts(self.plan(),execution={'mode':'dry-run','status':'dry_run_pass'},product={},post_source=self.tables(),post_destination=self.tables())
 def test_commit_unknown_stops(self):
  with self.assertRaisesRegex(TermError,'UNRESOLVED_COMMIT'):verify_committed_receipts(self.plan(),execution={},product={},post_source={},post_destination={},pending=True)
 def test_success_evidence_still_not_authority(self):
  p=self.plan();e={'mode':'apply','status':'sync_success','date':p['date'],'result':{'status':'sync_success','date':p['date'],'attempt_id':'fixture'}}
  receipt={'event':'sync_success','verified':True,'date':p['date'],'attempt_id':'fixture'}
  proof=verify_committed_receipts(p,execution=e,product=receipt,post_source=self.tables(),post_destination=self.tables())
  self.assertTrue(proof['commit_evidence_consistent']);self.assertFalse(proof['analysis_ready'])
 def test_post_audit_failure(self):
  p=self.plan();e={'mode':'apply','status':'sync_success','date':p['date'],'result':{'status':'sync_success','date':p['date'],'attempt_id':'fixture'}}
  receipt={'event':'sync_success','verified':True,'date':p['date'],'attempt_id':'fixture'}
  with self.assertRaises(TermError):verify_committed_receipts(p,execution=e,product=receipt,post_source=self.tables(),post_destination={})
 def test_history_plan_november_gap(self):
  windows=history_windows(through='2026-12-07',today='2026-12-08')
  self.assertEqual(windows[0]['from'],'2026-11-29');self.assertEqual(windows[-1]['to'],'2026-12-07');self.assertEqual(len(windows),2)
 def test_backfill_expansion_stops(self):
  with self.assertRaises(TermError):history_windows(start='2026-11-01',through='2026-12-07',today='2026-12-08')
 def test_operational_transport_disabled(self):
  with self.assertRaises(TermError):DisabledSSHTransport({'enabled':False}).exchange({})
  with self.assertRaises(TermError):DisabledSSHTransport({'enabled':True})
 def test_json_duplicates_and_floats(self):
  for raw in (b'{"x":1,"x":2}',b'{"x":0.1}',b'{"x":NaN}'):
   with self.assertRaises(TermError):strict(raw)
 def test_frame_size(self):
  a,b=socket.socketpair()
  try:
   a.sendall(struct.pack('!I',2**31))
   with self.assertRaises(TermError):read_frame(b)
  finally:a.close();b.close()
 def test_base64_bounds(self):
  with self.assertRaises(TermError):unb64('!invalid!')
  with self.assertRaises(TermError):unb64(base64.b64encode(b'123').decode(),2)
if __name__=='__main__':unittest.main()
