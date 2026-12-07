"""Scoped I/O adaptation for unchanged twelve-venue calculation/model code."""
from contextlib import redirect_stdout
from datetime import date,timedelta
from decimal import Decimal
import importlib
import importlib.util
import io
import json
from pathlib import Path
import socket
import sys
import types
from analysis.prerace.prediction_inputs import target_entries
from analysis.prerace.term_contract import TermError,digest

ROOT=Path(__file__).resolve().parents[2]
PLACES=('AMG','ASY','BWK','EDG','HWJ','KRY','MKN','TMG','TDA','OMR','SMS','SME')


def install_local_io(db):
    """Only use in a fresh preparation worker process, never a Web process."""
    import psycopg2
    import warnings
    from sklearn.exceptions import InconsistentVersionWarning
    warnings.filterwarnings('error',category=InconsistentVersionWarning)
    def local_config():return {'host':db.cfg['socket_dir'],'port':db.cfg['port'],'dbname':db.cfg['database'],'user':db.cfg['user'],'password':''}
    mod=types.ModuleType('db_config');mod.load_db_config=local_config
    sys.modules['db_config']=mod;sys.modules['common.db_config']=mod
    for path in (ROOT/'analysis',ROOT/'forecast',ROOT/'theories/course_correction'):
        sys.path.insert(0,str(path))
    def connect(*args,**kwargs):
        if args or any(kwargs.get(k,expected)!=expected for k,expected in [('host',db.cfg['socket_dir']),('port',db.cfg['port']),('dbname',db.cfg['database']),('database',db.cfg['database']),('user',db.cfg['user'])]):raise TermError('MODEL_CONNECTION_IDENTITY_MISMATCH')
        return db.borrow()
    psycopg2.connect=connect
    existing_socket=socket.socket
    class UnixOnlySocket(existing_socket):
        def __init__(self,family=socket.AF_INET,*args,**kwargs):
            if family in (socket.AF_INET,socket.AF_INET6):raise TermError('PREDICTION_NETWORK_FORBIDDEN')
            super().__init__(family,*args,**kwargs)
    socket.socket=UnixOnlySocket
    # Pure source import initializes only a local config dictionary; no .env is read.
    module=importlib.import_module('predict_pattern');module.connect_db=lambda:db.borrow()
    return {'network_policy':'AF_INET/AF_INET6 denied; all psycopg2 connections bound to verified owner','configuration':'local-only injected for this worker; existing files unchanged'}


def run_course_model(db,package,place,term_mode,*,baseline=False,race_codes=None):
    if place not in PLACES or term_mode not in ('official-effective','legacy-replay'):raise TermError('MODEL_PLACE_OR_TERM_MODE')
    if baseline and db.cfg['mode']!='isolated-fixture':raise TermError('BASELINE_REQUIRES_DISPOSABLE_DB')
    install_local_io(db)
    spec=importlib.util.spec_from_file_location('prerace_unchanged_course_live',ROOT/'forecast/tamagawa_center_signal_live_v1.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    import hashlib
    hashes=json.loads((ROOT/'config/prerace_course_model_hashes.json').read_text())['models']
    for path in (module.MODEL_PATHS[place],module.MODEL_PATHS[place].with_suffix('.json')):
        rel=str(path.relative_to(ROOT))
        if rel not in hashes or hashlib.sha256(path.read_bytes()).hexdigest()!=hashes[rel]:raise TermError('COURSE_MODEL_REPOSITORY_HASH_MISMATCH')
    target=date.fromisoformat(package['scope']['from']);codes=[x['race_code']for x in package['races']if x['venue']==place and x['status']=='scheduled'and not x['withdrawn_lanes']]
    if race_codes is not None:codes=[code for code in codes if code in set(race_codes)]
    if not codes:raise TermError('NO_ELIGIBLE_PLACE_RACES')
    entries={};selected=None;policy=None
    for code in codes:
        rows,selected,policy=target_entries(package,code,term_mode)
        for row in rows:
            for key,v in tuple(row.items()):
                if key.endswith('_rate')or key=='average_start':row[key]=None if v is None else Decimal(v)
        entries[code]={'date':target,'boats':rows}
    if not baseline:
        module.load_entries=lambda _: (entries,len(codes))
        # target entries NEVER query exhibition_live. All original historical SQL
        # is executed behind the owner's day-fenced read-only CTEs.
        selected_term=selected['manifest']['term_info'];module.term_info_for_date=lambda _:selected_term
        raw={row['player_id']:row for row in selected['rows']}
        def period_rows(terms):
            if terms!=[selected_term]:raise TermError('UNPINNED_RACER_TERM_QUERY')
            return {(selected_term,pid):{c:{'entry':row['course'+str(c)+'_entry'],'avg_rank':row['course'+str(c)+'_average_rank']}for c in range(1,7)}for pid,row in raw.items()}
        module.load_racer_results=period_rows
        def no_current_ex(*_args,**_kwargs):raise TermError('PREEX_CURRENT_EXHIBITION_FORBIDDEN')
        module.load_exhibition=no_current_ex;module.load_avg_exhibition=no_current_ex
    before=sys.argv;sys.argv=['tamagawa_center_signal_live_v1.py',str(target),'--place',place,'--base'];output=io.StringIO()
    try:
        with redirect_stdout(output):code=module.main()
    finally:sys.argv=before
    if code!=0:raise TermError('MODEL_COMPARISON_INPUT_OR_ARTIFACT_HELD'+(':'+output.getvalue()[-1200:]if db.cfg['mode']=='isolated-fixture'else''))
    result=json.loads(output.getvalue())
    artifact,model_hash=module.load_verified_artifact(module.MODEL_PATHS[place])
    usable=sum(not item.get('uses_exhibition',False)for targets in artifact['models'].values()for item in targets.values()if isinstance(item,dict))
    return {'status':'model_candidate_comparison','place':place,'term_mode':term_mode,'term_info':selected['manifest']['term_info'],'term_policy':policy,'unchanged_model_sha256':model_hash,'preex_model_targets':usable,'output':result,'output_sha256':digest(result),'training_policy_verified':False,'prediction_execution_allowed':False,'formal_prediction_eligible':False,'baseline':baseline,'data_generation_pinned':True}


def run_post_models_fixture(db,race_code):
    if db.cfg['mode']!='isolated-fixture':raise TermError('POSTEX_PREPARATION_FIXTURE_ONLY')
    import hashlib
    hashes=json.loads((ROOT/'config/prerace_post_model_hashes.json').read_text())['models']
    for path,expected in hashes.items():
        if hashlib.sha256((ROOT/path).read_bytes()).hexdigest()!=expected:raise TermError('POST_MODEL_REPOSITORY_HASH_MISMATCH')
    install_local_io(db)
    # This isolated path intentionally permits only the artificial current-exhibition
    # fixture. It is not reachable from the pre-exhibition runner.
    from ai_winrate_live_v5 import calculate
    import ai_tenkai_live_v1 as tenkai
    win=calculate(race_code)
    boats=win.get('boats',{})
    if isinstance(boats,list):boats={str(row.get('boat',row.get('lane',i+1))):row for i,row in enumerate(boats)}
    payload={'race_code':race_code,'ai_win_boats':boats,'course_by_boat':{str(i):i for i in range(1,7)},'kimarite_data':{}}
    result=tenkai.calculate(payload)
    if win.get('status')!='ok'or len(win.get('boats',{}))!=6 or result.get('status')!='ok'or not result.get('events'):raise TermError('POSTEX_FIXTURE_INFERENCE_NOT_READY')
    return {'post_win':win,'post_tenkai':result,'fixture_only':True,'formal_prediction_eligible':False,'verified_model_sha256':hashes}
