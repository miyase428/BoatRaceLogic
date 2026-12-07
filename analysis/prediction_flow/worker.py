"""Fresh, time-bounded comparison worker. Real DB modes are not enabled here."""
import argparse,json,os,sys,subprocess,time,resource
from pathlib import Path
from analysis.prerace.term_contract import read_json,TermError,digest

def main():
 p=argparse.ArgumentParser();p.add_argument('--request',required=True);a=p.parse_args();q=read_json(a.request)
 resource.setrlimit(resource.RLIMIT_AS,(2*1024**3,2*1024**3));resource.setrlimit(resource.RLIMIT_CPU,(60,60))
 from analysis.prediction_flow.recipe import fingerprint
 if q['recipe_sha256']!=fingerprint():raise TermError('FLOW_RECIPE_CHANGED')
 start=time.monotonic()
 try:
  cfg=read_json(q['db_config'])
  if cfg['mode']!='isolated-fixture':raise TermError('FLOW_REAL_DATABASE_NOT_APPROVED')
  from analysis.prerace.generation_store import GenerationStore
  from analysis.prerace.snapshot_contract import validate_package
  b=GenerationStore(q['store_root']).pin(q['generation']);validate_package(b,q['asset_root'])
  from analysis.prerace.local_database import LocalDatabase
  from analysis.prerace.predict import _process
  ex=read_json(q['exhibition'])if q.get('exhibition')else None
  if ex:
   from analysis.prediction_flow.pinned_database import PinnedExhibitionDatabase
   owner=PinnedExhibitionDatabase(cfg,b,ex,q['term_mode'],exported_snapshot=q['exported_snapshot'],history_packages=[GenerationStore(q['store_root']).pin(x)for x in q['history_generations']])
  else:owner=LocalDatabase(cfg,b['scope']['from'],exported_snapshot=q['exported_snapshot'],history_packages=[GenerationStore(q['store_root']).pin(x)for x in q['history_generations']])
  with owner as db:
   pid=db.connection.get_backend_pid();before=_process(pid)
   if q['kind']=='basic':
    from analysis.prerace.prediction_inputs import basic_context
    output={}
    for code in q['race_codes']:
     try:
      context=basic_context(db,b,code,q['term_mode']);run=subprocess.run(['/usr/bin/php',str(Path(__file__).resolve().parents[1]/'prerace/local_basic.php')],input=json.dumps(context),capture_output=True,text=True,timeout=20)
      if run.returncode:raise TermError('LOCAL_BASIC_INPUT_HELD')
      output[code]={'status':'ok','value':json.loads(run.stdout)}
     except Exception as e:output[code]={'status':'held','reason':str(e)if isinstance(e,TermError)else type(e).__name__}
   elif q['kind']=='pre_ml':
    from analysis.prerace.model_runtime import run_course_model
    output=run_course_model(db,b,q['place'],q['term_mode'],race_codes=q['race_codes'])
   elif q['kind']=='facts':
    from analysis.prerace.derived_history import prepare_facts
    facts=prepare_facts(db,q['places']);output={'hashes':facts['semantic_sha256'],'race_rows':len(facts['race_history_fact']),'sum_rows':len(facts['sum_history_fact']),'observed_at':facts['observed_at']}
   else:
    from analysis.prediction_flow.post_runtime import run_post
    output=run_post(db,b,ex,q['kind'],q['place'])
   after=_process(pid);metrics={'elapsed_seconds':time.monotonic()-start,'worker_maxrss_kib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,'worker_cpu_seconds':resource.getrusage(resource.RUSAGE_SELF).ru_utime+resource.getrusage(resource.RUSAGE_SELF).ru_stime,'postgres_cpu_seconds':None if before is None or after is None else after['cpu']-before['cpu'],'postgres_backend_pid':pid,'postgres_hwm_kib':None if after is None else after['hwm']}
  print(json.dumps({'status':'ok','output':output,'metrics':metrics},default=str));return 0
 except Exception as e:
  print(json.dumps({'status':'held','reason':str(e)if isinstance(e,TermError)else type(e).__name__}),file=sys.stderr);return 2
if __name__=='__main__':raise SystemExit(main())
