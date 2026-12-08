"""Fixture-only orchestration. Operational producer/apply/transport remain gated."""
from concurrent.futures import ThreadPoolExecutor,as_completed
from datetime import datetime,timedelta
import fcntl,os,json,time,threading
from pathlib import Path
from analysis.prerace.term_contract import TermError,digest,read_json,instant,JST
from analysis.prerace.generation_store import private,write_new,GenerationStore
from analysis.prerace.prediction_inputs import target_entries
from analysis.prerace.notices import NoticeJournal
from analysis.prediction_flow.results import envelope
from analysis.prediction_flow.runner import WorkerRunner

class FixtureLatest:
 """Uses the existing signed v2 contract; NOT a production delivery protocol."""
 def __init__(self,packets,clock):self.packets=packets;self.clock=clock;self.available=True;self.refresh_count=0
 def refresh(self,journal):
  if not self.available:raise TermError('UPSTREAM_LATEST_UNAVAILABLE')
  self.refresh_count+=1;notices={}
  for role,packet in self.packets.items():
   notices[role]=journal.observe(packet['index'],packet['event'],index_signature=packet['index_signature'],event_signature=packet['event_signature'],trust=packet['trust'],now=self.clock(),index_bytes=packet.get('index_bytes'),event_bytes=packet.get('event_bytes'))
  return notices

class Orchestrator:
 def __init__(self,*,root,db_config,input_store,assets,runtime_settings,latest,receiver,clock,workers=2,memory_budget_mib=768,guard=lambda:None,history_generations=()):
  self.root=private(root)
  resolved=self.root.resolve()
  if any(x==resolved or x in resolved.parents for x in [Path(__file__).resolve().parents[2],Path.home()/'boatrace-dashboard',Path.home()/'boatrace-dashboard-releases',Path.home()/'boatrace-dashboard-backups']):raise TermError('DEDICATED_FLOW_ROOT_REQUIRED')
  self.cfg=read_json(db_config)
  if self.cfg['mode']!='isolated-fixture':raise TermError('FLOW_OPERATIONAL_MODE_NOT_APPROVED')
  if type(workers)is not int or not 1<=workers<=2 or memory_budget_mib<workers*256 or memory_budget_mib>2048:raise TermError('FLOW_RESOURCE_BUDGET')
  self.db_config=str(db_config);self.store=GenerationStore(input_store);self.assets=str(assets);self.latest=latest;self.receiver=receiver;self.clock=clock;self.workers=workers;self.guard=guard;self.history_generations=list(history_generations);self.gate_lock=threading.RLock();self.return_lock=threading.RLock()
  for name in ['jobs','attempts','workers','notices','stages','state','summaries']:(self.root/name).mkdir(mode=0o700,exist_ok=True);private(self.root/name)
  self.journal=NoticeJournal(self.root/'notices');self.runner=WorkerRunner(self.root/'workers',runtime_settings,rss_limit_mib=memory_budget_mib//workers)
 def pair(self,b,*,ex=None):
  with self.gate_lock:
   self.guard()
   if list((self.root/'state').glob('*pending*')):raise TermError('UNRESOLVED_COMMIT_OR_GENERATION')
   if self.store.pending():raise TermError('GENERATION_PENDING')
   ready=self.latest.refresh(self.journal);roles={'historical','prediction'}|({'exhibition'}if ex else set())
   if set(ready)!=roles:raise TermError('BOTH_READINESS_STATES_REQUIRED')
   a,p=ready['historical'],ready['prediction'];day=instant(b['as_of']).date()
   if getattr(self.latest,'side',None)is None and (a.state!='historical_results_ready'or p.state!='prediction_inputs_ready'or a.event_id!=p.event_id or a.source_snapshot_id!=p.source_snapshot_id):raise TermError('READINESS_EVENT_PAIR_MISMATCH')
   if a.scope['to']!=str(day-timedelta(days=1))or p.scope!={'from':str(day),'to':str(day)}:raise TermError('READINESS_SCOPE_PAIR_MISMATCH')
   for n,expected in [(p,b)]+([(ready['exhibition'],ex)]if ex else[]):
    if n.state!='prediction_inputs_ready'or n.package_sha256!=digest(expected)or n.event_id!=expected['event_id']or n.source_snapshot_id!=expected['source_snapshot_id']:raise TermError('INPUT_EVENT_SUPERSEDED')
    if not n.fixture:raise TermError('REAL_NOTICE_EXECUTOR_NOT_APPROVED')
    if not 0<=(self.clock()-instant(expected['as_of'])).total_seconds()<=self.cfg['max_snapshot_age_seconds']:raise TermError('FLOW_INPUT_STALE')
   if getattr(self.latest,'side',None)is not None:self.latest.verify_pair(ready,b,ex)
   with self.return_lock:self.receiver.clear()
   self.last_historical_notice=a
   if getattr(self,'expected_history_hash',a.package_sha256)!=a.package_sha256:raise TermError('HISTORICAL_EVENT_SUPERSEDED')
   return ready['exhibition']if ex else p
 def history_fingerprint(self,db):
  from analysis.prerace.snapshot_contract import B
  rows={}
  for table in (*B,'race_master','race_result_detail','race_payouts','exhibition_live'):
   order={'race_entry':'lane_number','player_stats':'player_id','engine_specs':'motor_number','race_result_detail':'lane_number','exhibition_live':'entry_course'}.get(table)
   query='SELECT to_jsonb(t)::text FROM boat_race.'+table+' t ORDER BY race_code'+(','+order if order else'')+' LIMIT 200001'
   with db.borrow().cursor()as c:c.execute(query);rows[table]=[x[0]for x in c.fetchall()]
   if len(rows[table])>200000:raise TermError('FIXTURE_HISTORY_HASH_BUDGET')
  return digest(rows)
 def shared_request(self,b,gid,db,term_mode):
  from analysis.prediction_flow.recipe import fingerprint
  with db.connection.cursor()as c:c.execute('SELECT pg_export_snapshot()');snapshot=c.fetchone()[0]
  return {'db_config':self.db_config,'store_root':str(self.store.root),'generation':gid,'asset_root':self.assets,'term_mode':term_mode,'exported_snapshot':snapshot,'historical_sha256':self.history_fingerprint(db),'recipe_sha256':fingerprint(),'history_generations':self.history_generations}
 def morning(self,b,*,historical_audit,history_accept=lambda:None,term_mode='official-effective'):
  with self._lock():
   from analysis.prerace.local_database import LocalDatabase
   self._pending_jobs();notice=self.pair(b)
   with LocalDatabase(self.cfg,b['scope']['from'])as owner:return self._morning(b,owner,historical_audit,history_accept,term_mode,notice)
 def _morning(self,b,owner,historical_audit,history_accept,term_mode,notice):
  hist=historical_audit(owner)
  if hist.get('state')!='verified_equal':raise TermError('HISTORICAL_SYNC_OR_VERIFICATION_REQUIRED')
  history_notice=self.last_historical_notice
  if hist.get('source_package_sha256')!=history_notice.package_sha256 or hist.get('event_id')!=history_notice.event_id or hist.get('source_snapshot_id')!=history_notice.source_snapshot_id:raise TermError('HISTORICAL_AUDIT_NOTICE_MISMATCH')
  self.expected_history_hash=history_notice.package_sha256
  self.history_generations=sorted(set(self.history_generations+(history_accept()or[])));self.pair(b)
  scope={'kind':'current_inputs','from':b['scope']['from'],'to':b['scope']['to'],'max_rows':20000};receipt=self.store.accept(b,notice,self.assets,scope=scope);gid=receipt['generation_id'];self.store.pin(gid)
  common=self.shared_request(b,gid,owner,term_mode)
  # Derive only into an immutable private candidate cache; no real fact writer.
  facts=self.runner.run({**common,'kind':'facts','places':sorted({x['venue']for x in b['races']})});stage={'historical':hist,'facts':facts};stagekey=digest({'generation':gid,'term':term_mode,'historical':common['historical_sha256'],'recipe':common['recipe_sha256']})
  if not(self.root/'stages'/(stagekey+'.json')).exists():write_new(self.root/'stages'/(stagekey+'.json'),stage)
  groups={};skipped={}
  for race in b['races']:
   code=race['race_code'];reason=None
   if race['status']=='cancelled':reason='CANCELLED'
   elif race['withdrawn_lanes']:reason='WITHDRAWN_MODEL_NOT_ELIGIBLE'
   elif self.clock()>=instant(race['deadline_at']):reason='DEADLINE_PASSED'
   else:
    try:target_entries(b,code,term_mode)
    except TermError as e:reason=str(e)
   if reason:skipped[code]=reason
   else:groups.setdefault(race['venue'],[]).append(code)
  jobs=[]
  for place,codes in groups.items():
   jobs.append({**common,'kind':'basic','place':place,'race_codes':codes})
   if place in ('AMG','ASY','BWK','EDG','HWJ','KRY','MKN','TMG','TDA','OMR','SMS','SME'):jobs.append({**common,'kind':'pre_ml','place':place,'race_codes':codes})
  return self._jobs(jobs,b,notice,skipped)
 def daytime(self,b,ex,*,exhibition_store,verified_notice,term_mode='legacy-replay'):
  with self._lock():
   from analysis.prerace.local_database import LocalDatabase
   with LocalDatabase(self.cfg,b['scope']['from'])as owner:return self._daytime(b,ex,owner,exhibition_store,verified_notice,term_mode)
 def _daytime(self,b,ex,owner,exhibition_store,verified_notice,term_mode):
   self._pending_jobs();notice=self.pair(b,ex=ex);receipt=exhibition_store.receive(ex,b,verified_notice);gid=digest(b);self.store.pin(gid)
   path=self.root/'stages'/(receipt['sha256']+'.exhibition.json')
   if not path.exists():write_new(path,ex)
   common={**self.shared_request(b,gid,owner,term_mode),'exhibition':str(path),'place':ex['race_code'][8:11],'race_codes':[ex['race_code']]}
   jobs=[{**common,'kind':'post_core'}]
   if common['place']in ('AMG','ASY','BWK','EDG','HWJ','KRY','MKN','TMG','TDA','OMR','SMS','SME'):jobs.append({**common,'kind':'post_course'})
   return self._jobs(jobs,b,notice,{},ex=ex)
 def _pending_jobs(self):
  if any(not(self.root/'jobs'/p.name).exists()for p in(self.root/'attempts').glob('*.json')):raise TermError('UNRESOLVED_PREDICTION_JOB_REQUIRES_REVIEW')
 def _lock(self):
  from contextlib import contextmanager
  @contextmanager
  def owned():
   fd=os.open(self.root/'orchestrator.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
   try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);yield
   finally:os.close(fd)
  return owned()
 def _jobs(self,jobs,b,notice,skipped,*,ex=None):
  started=time.monotonic();outcomes=[]
  def job(request):
   from analysis.prediction_flow.recipe import task_key
   key=task_key(request);done=self.root/'jobs'/(key+'.json')
   self.pair(b,ex=ex)
   if done.exists():
    previous=read_json(done)
    if previous.get('job_id')!=key or previous.get('kind')!=request['kind']or previous.get('place')!=request['place']:raise TermError('JOB_RECEIPT_IDENTITY')
    if previous['status']=='completed':
     from analysis.prediction_flow.results import validate_result
     for result_hash in previous['result_hashes']:
      packet=self.receiver.get(result_hash);validate_result(packet)
      if packet['b_generation']!=digest(b)or packet['historical_sha256']!=request['historical_sha256']or packet['recipe_sha256']!=request['recipe_sha256']:raise TermError('RESUMED_RESULT_INPUT_MISMATCH')
    return {**previous,'duplicate_job_ignored':True}
   write_new(self.root/'attempts'/(key+'.json'),{'request_sha256':key,'started_at':self.clock().isoformat()})
   try:
    value=self.runner.run(request);self.pair(b,ex=ex);output=value['output'];packets=[];held_races={}
    kind={'basic':'pre_basic','pre_ml':'pre_course_ml','post_core':'post_core','post_course':'post_course_ml'}[request['kind']]
    models=output.get('models',{})if request['kind'].startswith('post')else({'course-model':output['unchanged_model_sha256']}if request['kind']=='pre_ml'else{})
    if request['kind']=='basic':
     import hashlib
     from analysis.prediction_flow.recipe import ROOT
     models={path:hashlib.sha256((ROOT/path).read_bytes()).hexdigest()for path in ['common/primary_score_calculator.php','web/logic/BaseWinRateLogic.php']}
    versions={path:(output.get('output',{}).get('version','source-sha256')if request['kind']=='pre_ml'else Path(path).stem)for path in models}
    for code in request['race_codes']:
     if ex is None and self.clock()>=instant(next(x for x in b['races']if x['race_code']==code)['deadline_at']):continue
     if request['kind']=='basic':
      result={'race_code':code,**output[code]}
      if result['status']=='held':held_races[code]=result.get('reason','INPUT_HELD')
     elif request['kind']=='pre_ml':
      raw=output['output'];result={'race_code':code,'matches':{course:{code:matches[code]}for course,matches in raw.get('matches',{}).items()if code in matches},'readiness':raw.get('readiness_decisions',{}).get(code,{}),'model_version':raw.get('version')}
     else:result=output
     packet=envelope(b=b,ex=ex,kind=kind,result=result,models=models,term={'mode':request['term_mode'],'training_policy_verified':False},sequence=notice.sequence,historical_sha256=request['historical_sha256'],recipe_sha256=request['recipe_sha256'],model_versions=versions,executed_at=self.clock().isoformat(),as_of=ex['as_of']if ex else b['as_of']);self.pair(b,ex=ex);
     with self.return_lock:packets.append(self.receiver.receive(packet))
    record={'status':'completed','job_id':key,'kind':request['kind'],'place':request['place'],'returned':len(packets),'held_races':held_races,'result_hashes':[p['sha256']for p in packets],'metrics':value['metrics']}
   except Exception as e:
    record={'status':'held','job_id':key,'kind':request['kind'],'place':request['place'],'returned':0,'reason':str(e)if isinstance(e,TermError)else type(e).__name__}
   write_new(done,record)
   if record['status']=='held'and record['reason'].startswith(('UPSTREAM_','BRIDGE_','LATEST_ATTEMPT_FAILED','UNRESOLVED_','SIGNATURE_','NOTICE_','LINK_','SIDE_')):raise TermError(record['reason'])
   return record
  with ThreadPoolExecutor(max_workers=self.workers)as pool:
   futures=[pool.submit(job,q)for q in jobs]
   for future in as_completed(futures):outcomes.append(future.result())
  return {'status':'comparison_complete'if all(x['status']=='completed'and not x.get('held_races')for x in outcomes)else'partial_held','jobs':outcomes,'skipped_races':skipped,'jobs_total':len(jobs),'returned':sum(x['returned']for x in outcomes),'elapsed_seconds':time.monotonic()-started,'workers':self.workers,'formal_eligible':False}
