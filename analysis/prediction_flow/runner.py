"""Bounded process groups and private fixture-only task receipts."""
import json,os,signal,subprocess,time,threading,re
from pathlib import Path
from analysis.prerace.term_contract import read_json,digest,TermError
from analysis.prerace.generation_store import private,write_new
from analysis.prediction_flow.results import encoded
ROOT=Path(__file__).resolve().parents[2]

class WorkerRunner:
 def __init__(self,root,settings,rss_limit_mib=384):self.root=private(root);self.settings=read_json(settings);self.rss_limit_kib=rss_limit_mib*1024
 def run(self,request):
  from analysis.prediction_flow.recipe import task_key
  identity=task_key(request);cache=self.root/(identity+'.json')
  receipt=self.root/(identity+'.cache-receipt.json')
  if cache.exists():
   if not receipt.exists():raise TermError('FLOW_CACHE_PENDING')
   value=read_json(cache);proof=read_json(receipt)
   if proof.get('task_id')!=identity or proof.get('result_sha256')!=digest(value):raise TermError('FLOW_CACHE_HASH_MISMATCH')
   return value
  if receipt.exists():raise TermError('FLOW_CACHE_RECEIPT_WITHOUT_VALUE')
  req=self.root/(identity+'-'+__import__('secrets').token_hex(4)+'.request.json')
  if not req.exists():write_new(req,request)
  place=request.get('place');legacy=place in ('AMG','ASY','BWK','EDG','HWJ','MKN')and request['kind']in ('pre_ml','post_course')
  profile=self.settings['legacy141'if legacy else'modern191'];venv=Path(profile['root']);native=Path(profile['native_library_dir'])
  if venv.is_symlink()or venv.stat().st_uid!=os.getuid()or venv.stat().st_mode&0o077 or native.parent!=venv/'lib':raise TermError('FLOW_PRIVATE_RUNTIME_REQUIRED')
  env={k:v for k,v in os.environ.items()if not k.startswith('PG')and k not in ('PYTHONPATH','LD_PRELOAD','LD_LIBRARY_PATH')};env.update(LD_LIBRARY_PATH=str(native),PYTHONDONTWRITEBYTECODE='1',OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
  process=subprocess.Popen([str(venv/'bin/python'),'-B','-m','analysis.prediction_flow.worker','--request',str(req)],cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,start_new_session=True)
  stop=threading.Event();exceeded=[]
  def monitor():
   while not stop.wait(.1)and process.poll()is None:
    try:
     match=re.search(r'^VmRSS:\s+(\d+)',Path('/proc',str(process.pid),'status').read_text(),re.M)
     if match and int(match.group(1))>self.rss_limit_kib and process.poll()is None:
      exceeded.append(True);os.killpg(process.pid,signal.SIGKILL);return
    except (OSError,ProcessLookupError):return
  thread=threading.Thread(target=monitor,daemon=True);thread.start()
  try:
   out,err=process.communicate(timeout=90)
  except BaseException:
   try:os.killpg(process.pid,signal.SIGTERM)
   except ProcessLookupError:pass
   try:process.communicate(timeout=3)
   except subprocess.TimeoutExpired:
    os.killpg(process.pid,signal.SIGKILL);process.communicate(timeout=3)
   raise
  finally:stop.set();thread.join(timeout=1)
  if exceeded:raise TermError('FLOW_MEMORY_BUDGET_EXCEEDED')
  if process.returncode:raise TermError('FLOW_WORKER_HELD:'+err[-500:])
  if len(out)>16*1024*1024:raise TermError('FLOW_OUTPUT_BUDGET')
  result=encoded(json.loads(out));write_new(cache,result);write_new(receipt,{'task_id':identity,'result_sha256':digest(result)});return result
