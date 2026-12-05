"""Explicit preparation worker. No live/formal output, acceptance or DB writer."""
import argparse
from datetime import date
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import time
from analysis.prerace.term_contract import read_json,TermError
from analysis.prerace.local_database import LocalDatabase
from analysis.prerace.generation_store import GenerationStore
from analysis.prerace.prediction_inputs import basic_context


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--comparison-only',action='store_true',required=True);ap.add_argument('--db-config',required=True);ap.add_argument('--store-root',required=True);ap.add_argument('--generation',required=True);ap.add_argument('--asset-root',required=True);ap.add_argument('--history-generation',action='append',default=[]);ap.add_argument('--race-code');ap.add_argument('--place');ap.add_argument('--term-mode',choices=['official-effective','legacy-replay'],required=True);ap.add_argument('--baseline-fixture',action='store_true');ap.add_argument('--post-fixture',action='store_true');a=ap.parse_args()
    start=time.monotonic()
    try:
        store=GenerationStore(a.store_root);package=store.pin(a.generation);history=[store.pin(x)for x in a.history_generation]
        from analysis.prerace.snapshot_contract import validate_package
        validate_package(package,a.asset_root)
        if package['kind']!='current_inputs':raise TermError('CURRENT_INPUT_GENERATION_REQUIRED')
        cfg=read_json(a.db_config)
        if cfg.get('mode')=='analysis-readonly':
            from datetime import datetime
            from analysis.prerace.term_contract import JST,instant
            now=datetime.now(JST);stamp=instant(package['as_of'])
            if package['scope']['to']!=str(now.date())or not 0<=(now-stamp).total_seconds()<=cfg['max_snapshot_age_seconds']:raise TermError('CURRENT_SNAPSHOT_STALE')
            if any(now>=instant(x['deadline_at'])for x in package['races']if (not a.race_code or x['race_code']==a.race_code)and (not a.place or x['venue']==a.place)and x['status']=='scheduled'and not x['withdrawn_lanes']):raise TermError('DEADLINE_PASSED')
        with LocalDatabase(cfg,date.fromisoformat(package['scope']['from']),history_packages=history,fixture_baseline=a.baseline_fixture or a.post_fixture)as db:
            pid=db.connection.get_backend_pid();before=_process(pid)
            if a.place:
                from analysis.prerace.model_runtime import run_course_model
                result=run_course_model(db,package,a.place,a.term_mode,baseline=a.baseline_fixture)
            elif a.post_fixture:
                from analysis.prerace.model_runtime import run_post_models_fixture
                result=run_post_models_fixture(db,a.race_code)
            else:
                context=basic_context(db,package,a.race_code,a.term_mode)
                env={k:v for k,v in os.environ.items()if not k.startswith('PG')};q=subprocess.run(['/usr/bin/php',str(Path(__file__).with_name('local_basic.php'))],input=json.dumps(context),capture_output=True,text=True,env=env,timeout=90)
                if q.returncode:
                    if cfg['mode']=='isolated-fixture':raise TermError('LOCAL_PHP_COMPARISON_HELD:'+q.stderr[-1000:])
                    raise TermError('LOCAL_PHP_COMPARISON_HELD')
                result=json.loads(q.stdout)
            after=_process(pid);result['database_identity']=db.identity;result['source_query_count']=db.query_count
            result['performance']={'elapsed_seconds':round(time.monotonic()-start,6),'python_cpu_seconds':resource.getrusage(resource.RUSAGE_SELF).ru_utime+resource.getrusage(resource.RUSAGE_SELF).ru_stime,'python_maxrss_kib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,'postgres_backend_pid':pid,'postgres_cpu_seconds':None if before is None or after is None or before['start']!=after['start']else after['cpu']-before['cpu'],'postgres_maxrss_reference_kib':None if after is None else after['hwm']}
            result['generation_id']=a.generation;result['history_generations']=a.history_generation;result['prediction_execution_allowed']=False
        print(json.dumps(result,ensure_ascii=False,default=str));return 0
    except Exception as ex:
        if 'cfg'in locals()and cfg.get('mode')=='isolated-fixture':
            import traceback;traceback.print_exc(file=sys.stderr)
        print(json.dumps({'status':'held','reason':str(ex)if isinstance(ex,TermError)else type(ex).__name__,'prediction_execution_allowed':False}),file=sys.stderr);return 2


def _process(pid):
    try:
        raw=Path('/proc',str(pid),'stat').read_text().split(') ',1)[1].split();status=Path('/proc',str(pid),'status').read_text();import re
        m=re.search(r'^VmHWM:\s+(\d+)',status,re.M)
        return {'start':raw[19],'cpu':(int(raw[11])+int(raw[12]))/os.sysconf('SC_CLK_TCK'),'hwm':int(m.group(1))if m else None}
    except (OSError,ValueError,IndexError):return None


if __name__=='__main__':raise SystemExit(main())
