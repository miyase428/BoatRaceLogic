"""Private fixture queue: globally two jobs, immutable generation and no formal writer."""
from concurrent.futures import ThreadPoolExecutor,wait,FIRST_COMPLETED
from contextlib import contextmanager
import fcntl,os,re,time
from pathlib import Path
from analysis.prerace.term_contract import TermError,digest,read_json,instant
from analysis.prerace.generation_store import private,write_new
from analysis.prediction_flow.results import encoded
from .transport import private_store

FIELDS={'format','race_code','b_generation','exhibition_generation','models_sha256','as_of','deadline_at','received_at'}

def ticket_from_inputs(b,ex,received_at):
 from analysis.prediction_flow.exhibition import validate_exhibition
 from analysis.prediction_flow.recipe import fingerprint,ROOT
 validate_exhibition(ex,b)
 models={}
 for name in ('prerace_post_model_hashes.json','prerace_place_model_hashes.json','prerace_course_model_hashes.json'):
  for path,sha in read_json(ROOT/'config'/name)['models'].items():
   if path in models and models[path]!=sha:raise TermError('QUEUE_MODEL_MANIFEST_CONFLICT')
   models[path]=sha
 # Model identity also pins calculation code; completed results cannot survive a
 # release/code change merely because the fitted weights stayed identical.
 identity={'models':models,'recipe_sha256':fingerprint()}
 return {'format':'boatrace-exhibition-queue-fixture/v1','race_code':ex['race_code'],'b_generation':digest(b),'exhibition_generation':digest(ex),'models_sha256':digest(identity),'as_of':ex['as_of'],'deadline_at':ex['deadline_at'],'received_at':received_at}

class ExhibitionQueue:
 def __init__(self,root,*,clock,workers=2):
  if type(workers)is not int or not 1<=workers<=2:raise TermError('QUEUE_WORKERS_BOUNDS')
  self.store=private_store(root);self.root=self.store.root;self.clock=clock;self.workers=workers
  for name in ('tickets','latest','jobs','running'):(self.root/name).mkdir(mode=0o700,exist_ok=True);private(self.root/name)
 def validate(self,t):
  if set(t)!=FIELDS or t['format']!='boatrace-exhibition-queue-fixture/v1'or not re.fullmatch('[0-9]{8}[A-Z]{3}[0-9]{2}',t['race_code']):raise TermError('QUEUE_TICKET_SCHEMA')
  for k in ('b_generation','exhibition_generation','models_sha256'):
   if not re.fullmatch('[a-f0-9]{64}',t[k]):raise TermError('QUEUE_HASH')
  if instant(t['received_at'])>self.clock():raise TermError('QUEUE_FUTURE_INPUT')
  if not instant(t['as_of'])<=instant(t['received_at'])or instant(t['as_of'])>=instant(t['deadline_at']):raise TermError('QUEUE_TIME')
  return digest({k:t[k]for k in ('race_code','b_generation','exhibition_generation','models_sha256')})
 def enqueue(self,t):
  key=self.validate(t)
  with self.store.lock():
   latest=self.root/'latest'/(t['race_code']+'.json')
   if latest.exists():
    old=read_json(latest)
    if old['key']==key:return {'status':'duplicate','key':key}
    if instant(t['as_of'])<=instant(old['as_of']):raise TermError('QUEUE_OLD_OR_CONFLICTING_GENERATION')
   ticket=self.root/'tickets'/(key+'.json')
   if ticket.exists():raise TermError('QUEUE_REUSED_KEY_WITH_DIFFERENT_TIME')
   write_new(ticket,t)
   # A versioned latest pointer is atomically replaced; old tickets/results remain.
   # Imported path is not a DB entry; use the existing generic durable writer.
   raw={'key':key,'as_of':t['as_of']}
   import tempfile,json
   fd,name=tempfile.mkstemp(prefix='.latest-',dir=self.root/'latest')
   try:
    os.fchmod(fd,0o600)
    with os.fdopen(fd,'wb',closefd=False)as f:f.write(__import__('analysis.prerace.term_contract',fromlist=['canonical']).canonical(raw));f.flush();os.fsync(f.fileno())
    os.close(fd);fd=-1;os.replace(name,latest)
    d=os.open(latest.parent,os.O_RDONLY|os.O_DIRECTORY);os.fsync(d);os.close(d)
   finally:
    if fd>=0:os.close(fd)
    Path(name).unlink(missing_ok=True)
   return {'status':'queued','key':key}
 def assert_current(self,t):
  if(self.root/'global-hold.json').exists():raise TermError('QUEUE_GLOBAL_HOLD')
  key=self.validate(t);latest=read_json(self.root/'latest'/(t['race_code']+'.json'))
  if latest['key']!=key:raise TermError('QUEUE_SUPERSEDED')
  if self.clock()>=instant(t['deadline_at']):raise TermError('QUEUE_DEADLINE_PASSED')
 def run(self,calculate,*,stop_after=None):
  fd=os.open(self.root/'run.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
  try:
   fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
   if(self.root/'global-hold.json').exists():raise TermError('QUEUE_GLOBAL_HOLD_NO_RETRY')
   unresolved=[p.stem for p in(self.root/'running').glob('*.json')if not(self.root/'jobs'/p.name).exists()]
   if unresolved:raise TermError('QUEUE_UNKNOWN_OUTCOME_NO_RETRY')
   start=time.monotonic();running={};events=[];submitted=0;maximum=0
   def execute(key,t):
    began=self.clock();mono=time.monotonic()
    try:
     self.assert_current(t);value=encoded(calculate(t));self.assert_current(t)
     if not isinstance(value,dict)or value.get('formal_eligible')is not False:raise TermError('QUEUE_FORMAL_OUTPUT_FORBIDDEN')
     result={'status':'completed','result_sha256':digest(value),'formal_eligible':False}
    except TermError as e:
     global_hold=str(e).startswith(('UPSTREAM_','BRIDGE_','LATEST_ATTEMPT_FAILED','UNRESOLVED_','SIGNATURE_','NOTICE_','LINK_','SIDE_'))
     if global_hold:
      try:write_new(self.root/'global-hold.json',{'ticket':key,'reason':str(e),'automatic_retry':False})
      except FileExistsError:pass
     result={'global_hold':global_hold,'status':'superseded'if str(e)in ('QUEUE_SUPERSEDED','INPUT_EVENT_SUPERSEDED')else'expired'if str(e)=='QUEUE_DEADLINE_PASSED'else'held','reason':str(e),'formal_eligible':False}
    except Exception as e:result={'status':'held','reason':type(e).__name__,'formal_eligible':False}
    result.update(key=key,race_code=t['race_code'],exhibition_generation=t['exhibition_generation'],queue_wait_seconds=max(0,(began-instant(t['received_at'])).total_seconds()),calculation_seconds=time.monotonic()-mono,total_from_received_seconds=max(0,(self.clock()-instant(t['received_at'])).total_seconds()))
    write_new(self.root/'jobs'/(key+'.json'),encoded(result));return result
   with ThreadPoolExecutor(max_workers=self.workers)as pool:
    while True:
     candidates=[]
     for p in(self.root/'tickets').glob('*.json'):
      if not(self.root/'running'/p.name).exists()and not(self.root/'jobs'/p.name).exists():
       t=read_json(p);candidates.append((instant(t['received_at']),p.stem,t))
     candidates.sort(key=lambda x:(x[0],x[1]))
     if(self.root/'global-hold.json').exists():candidates=[]
     while candidates and len(running)<self.workers and(stop_after is None or submitted<stop_after):
      _,key,t=candidates.pop(0);write_new(self.root/'running'/(key+'.json'),{'key':key,'ticket_sha256':digest(t),'started_at':self.clock().isoformat()})
      future=pool.submit(execute,key,t);running[future]=key;submitted+=1;maximum=max(maximum,len(running))
     if not running:break
     done,_=wait(running,return_when=FIRST_COMPLETED)
     for f in done:events.append(f.result());running.pop(f)
     if stop_after is not None and submitted>=stop_after and not running:break
   return {'jobs':events,'max_parallel_jobs':maximum,'elapsed_seconds':time.monotonic()-start,'formal_eligible':False,'fixture_only':True}
  finally:os.close(fd)
