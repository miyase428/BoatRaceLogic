"""Strict signed side evidence for the pinned Ubuntu PR3 contract.
No apply authority: callers still need fresh v2 notices and separate sync receipts.
"""
import hashlib,os,re,stat,threading
from datetime import timedelta
from pathlib import Path
from analysis.prerace.term_contract import TermError,canonical,digest,instant,day,read_json
from analysis.prerace.notices import _signature
from analysis.prerace.generation_store import write_new
from .transport import strict,unb64,private_store

_LOCKS={}

class SideEvidence:
 def __init__(self,root,*,trust,clock):
  self.store=private_store(root);self.trust=trust;self.clock=clock;self._lock=_LOCKS.setdefault(str(self.store.root.resolve()),threading.RLock())
  if set(trust)!={'producer','epoch','identity','allowed_signers','allowed_signers_sha256','fixture','max_age_seconds'}:raise TermError('SIDE_EXPLICIT_TRUST')
  if type(trust['max_age_seconds'])is not int or not 1<=trust['max_age_seconds']<=300:raise TermError('SIDE_MAX_AGE')
 def signed_raw(self,wire,namespace):
  if not isinstance(wire,dict)or set(wire)!={'payload','signature'}:raise TermError('SIDE_WIRE_FIELDS')
  raw=unb64(wire['payload'],1024*1024);obj=strict(raw);sigraw=unb64(wire['signature'],16384)
  if not isinstance(obj,dict):raise TermError('SIDE_OBJECT')
  t=self.trust;signers=Path(t['allowed_signers']);st=signers.lstat()
  if signers.is_symlink()or not signers.is_file()or st.st_uid!=os.getuid()or stat.S_IMODE(st.st_mode)!=0o600 or hashlib.sha256(signers.read_bytes()).hexdigest()!=t['allowed_signers_sha256']:raise TermError('SIDE_SIGNER_TRUST')
  sig=self.store.root/'staging'/(hashlib.sha256(sigraw).hexdigest()+'.sig')
  if not sig.exists():
   fd=os.open(sig,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
   with os.fdopen(fd,'wb')as f:f.write(sigraw)
  if sig.is_symlink()or sig.read_bytes()!=sigraw:raise TermError('SIDE_SIGNATURE_CHANGED')
  _signature(obj,sig,signers,t['identity'],namespace,raw)
  return obj,raw
 def signed(self,wire,namespace):
  return self.signed_raw(wire,namespace)[0]
 def highwater(self,kind,key,seq,obj):
  if type(seq)is not int or seq<0:raise TermError('SIDE_SEQUENCE')
  record={'producer':self.trust['producer'],'epoch':self.trust['epoch'],'kind':kind,'key':key,'sequence':seq,'sha256':digest(obj)}
  name=digest({k:record[k]for k in ('producer','epoch','kind','key')})
  with self._lock,self.store.lock():
   records=[read_json(p)for p in(self.store.root/'receipts').glob(name+'-*.json')]
   if records and seq<max(x['sequence']for x in records):raise TermError('SIDE_OLD_GENERATION')
   same=[x for x in records if x['sequence']==seq]
   if same and same!=[record]:raise TermError('SIDE_SEQUENCE_REUSED')
   if not same:write_new(self.store.root/'receipts'/(name+'-'+str(seq)+'.json'),record)
 def link(self,wire,*,notices,completion,historical_results,historical_results_sha256,history,history_sha256,b):
  x=self.signed(wire,'boatrace-acquisition-link')
  common={'format','attempt_id','target_day','sequence','created_at','state'}
  if x.get('format')!='boatrace-daily-acquisition-link/v2'or not re.fullmatch('[A-Za-z0-9_.-]{1,100}',x.get('attempt_id','')):raise TermError('LINK_V2_REQUIRED')
  fields={'step7a_completion','historical_results_a','history_b','current_b'}
  if set(x)!=(common|(fields if x.get('state')=='ready'else{'reason'})):raise TermError('LINK_FIELDS')
  if not 0<=(self.clock()-instant(x['created_at'])).total_seconds()<=self.trust['max_age_seconds']:raise TermError('LINK_STALE')
  if x['target_day']!=b['scope']['from']or b['scope']!={'from':x['target_day'],'to':x['target_day']}:raise TermError('LINK_TARGET_DAY')
  self.highwater('daily',x['target_day'],x['sequence'],x)
  if x['state']!='ready':raise TermError('LINK_LATEST_FAILED')
  a,p=notices['historical'],notices['prediction']
  step7a=x['step7a_completion'];a_result=x['historical_results_a'];h=x['history_b'];v=x['current_b']
  if any(not isinstance(item,dict)for item in(step7a,a_result,h,v)):raise TermError('LINK_STREAM_FIELDS')
  if set(step7a)!={'event_id','evidence_sha256','covers_through'}or set(a_result)!={'source_snapshot_id','package_sha256','scope','tables'}or set(h)!={'event_id','source_snapshot_id','package_sha256','scope'}or set(v)!={'event_id','source_snapshot_id','package_sha256','scope'}:raise TermError('LINK_STREAM_FIELDS')
  if completion.get('format')!='dashboard-acquisition-completion/v1'or completion.get('status')!='success'or completion.get('exit_code')!=0 or completion.get('tables')!={k:'success'for k in ('race_master','race_result_detail','race_payouts')}:raise TermError('LINK_COMPLETION_FAILED')
  result_fields={'format','attempt_id','target_day','source_snapshot_id','scope','tables'}
  if not isinstance(historical_results,dict)or set(historical_results)!=result_fields or historical_results['format']!='boatrace-historical-results-evidence/v1'or historical_results['attempt_id']!=x['attempt_id']or historical_results['target_day']!=x['target_day']:raise TermError('LINK_HISTORICAL_A_ATTEMPT')
  if not isinstance(historical_results['scope'],dict)or not isinstance(historical_results['tables'],dict)or set(historical_results['scope'])!={'from','to'}or set(historical_results['tables'])!={'race_master','race_result_detail','race_payouts'}or not re.fullmatch('[A-Za-z0-9_-]{1,100}',historical_results['source_snapshot_id']):raise TermError('LINK_HISTORICAL_A_SCHEMA')
  for item in historical_results['tables'].values():
   if not isinstance(item,dict)or set(item)!={'row_count','rows_sha256'}or type(item['row_count'])is not int or item['row_count']<0 or not re.fullmatch('[a-f0-9]{64}',item['rows_sha256']):raise TermError('LINK_HISTORICAL_A_CONTENT')
  if step7a!={'event_id':completion['event_id'],'evidence_sha256':digest(completion),'covers_through':completion['covers_through']}:raise TermError('LINK_STEP7A_BINDING')
  if not re.fullmatch('[a-f0-9]{64}',historical_results_sha256)or not re.fullmatch('[a-f0-9]{64}',history_sha256):raise TermError('LINK_PACKAGE_HASH')
  expected_a={'source_snapshot_id':historical_results['source_snapshot_id'],'package_sha256':historical_results_sha256,'scope':historical_results['scope'],'tables':historical_results['tables']}
  if a_result!=expected_a:raise TermError('LINK_HISTORICAL_A_BINDING')
  expected_h={'event_id':history['event_id'],'source_snapshot_id':history['source_snapshot_id'],'package_sha256':history_sha256,'scope':history['scope']}
  if h!=expected_h or completion['covers_through']!=a_result['scope']['to']or history['kind']!='history_b'or history['scope']!=a_result['scope']or h['scope']['to']!=str(day(x['target_day'])-timedelta(days=1)):raise TermError('LINK_HISTORY_B_BINDING')
  if v!={'event_id':b['event_id'],'source_snapshot_id':b['source_snapshot_id'],'package_sha256':digest(b),'scope':b['scope']}:raise TermError('LINK_PREDICTION_BINDING')
  if a.state!='historical_results_ready'or p.state!='prediction_inputs_ready'or a.package_sha256!=digest(completion)or a.event_id!=completion['event_id']or a.scope['to']!=a_result['scope']['to']or p.package_sha256!=digest(b)or p.event_id!=b['event_id']or p.source_snapshot_id!=b['source_snapshot_id']or p.scope!=b['scope']or a.producer!=self.trust['producer']or p.producer!=a.producer:raise TermError('LINK_NOTICE_BINDING')
  for pkg in (history,b):
   if instant(pkg['as_of'])>instant(x['created_at']):raise TermError('LINK_FUTURE_EVIDENCE')
  return x
 def exhibition(self,wire,delivery_wire,*,notice,notice_hashes,b,ex):
  x,evidence_raw=self.signed_raw(wire,'boatrace-exhibition-ready')
  delivery,_=self.signed_raw(delivery_wire,'boatrace-exhibition-ready-delivery')
  expected={'format':'boatrace-exhibition-ready-evidence/v1','race_code':ex['race_code'],'event_id':ex['event_id'],'b_generation':digest(b),'exhibition_package_sha256':digest(ex),'source_snapshot_id':ex['source_snapshot_id'],'observed_as_of':ex['as_of'],'deadline_at':ex['deadline_at']}
  if set(x)!=set(expected)|{'correction_generation'}or any(x[k]!=v for k,v in expected.items()):raise TermError('EX_READY_BINDING')
  if ex['b_generation']!=digest(b)or ex['phase']!='before_deadline'or instant(ex['as_of'])>=instant(ex['deadline_at'])or self.clock()>=instant(ex['deadline_at']):raise TermError('EX_READY_DEADLINE')
  if not 0<=(self.clock()-instant(ex['as_of'])).total_seconds()<=self.trust['max_age_seconds']:raise TermError('EX_READY_STALE')
  if notice.state!='prediction_inputs_ready'or notice.package_sha256!=digest(ex)or notice.event_id!=ex['event_id']or notice.source_snapshot_id!=ex['source_snapshot_id']or notice.producer!=self.trust['producer']:raise TermError('EX_READY_NOTICE')
  if not isinstance(notice_hashes,dict)or set(notice_hashes)!={'index','event'}or any(not re.fullmatch('[a-f0-9]{64}',value)for value in notice_hashes.values()):raise TermError('EX_DELIVERY_NOTICE_HASHES')
  expected_delivery={'format':'boatrace-exhibition-ready-delivery/v1','race_code':ex['race_code'],'sequence':notice.sequence,'event_id':ex['event_id'],'correction_generation':x['correction_generation'],'b_generation':digest(b),'exhibition_package_sha256':digest(ex),'notice_index_sha256':notice_hashes['index'],'notice_event_sha256':notice_hashes['event'],'side_evidence_sha256':hashlib.sha256(evidence_raw).hexdigest()}
  if delivery!=expected_delivery:raise TermError('EX_DELIVERY_BINDING')
  self.highwater('exhibition-delivery',ex['race_code'],delivery['sequence'],delivery)
  self.highwater('exhibition',ex['race_code'],x['correction_generation'],x)
  return {'evidence':x,'delivery':delivery}
