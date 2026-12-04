#!/usr/bin/env python3
"""Explicit disposable PostgreSQL test. No live DB, SSH or real model access."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys

REPO = Path(__file__).resolve().parents[3]
PG = Path('/usr/lib/postgresql/17/bin')
PRODUCT = ['analysis/racer_term_policy.py', 'analysis/prerace/__init__.py',
           'analysis/prerace/term_contract.py', 'analysis/prerace/inspect_terms.py']
FIXTURE = 'analysis/prerace/tests/fixture_support.py'


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run-isolated',action='store_true');ap.add_argument('--source-commit',required=True);ap.add_argument('--evidence-dir',required=True);a=ap.parse_args()
    if not a.run_isolated or os.getuid()==0 or not re.fullmatch('[a-f0-9]{40}',a.source_commit):ap.error('Explicit non-root isolated source checkpoint required')
    subprocess.run(['git','merge-base','--is-ancestor',a.source_commit,'HEAD'],cwd=REPO,check=True,capture_output=True)
    blobs={}
    for rel in PRODUCT+[FIXTURE]:
        raw=subprocess.check_output(['git','show',a.source_commit+':'+rel],cwd=REPO)
        if raw!=(REPO/rel).read_bytes():raise RuntimeError('Pinned dependency changed')
        blobs[rel]=raw
    audit=Path(a.evidence_dir)
    if not audit.is_absolute() or audit.exists() or not audit.parent.is_dir():raise RuntimeError('New evidence directory required')
    os.umask(0o077);audit.mkdir(mode=0o700);root=Path('/tmp')/('boatrace-prerace-term-'+secrets.token_hex(6));root.mkdir(mode=0o700);identity=(root.stat().st_dev,root.stat().st_ino);results=[];start_attempted=False
    env={k:v for k,v in os.environ.items() if not k.startswith('PG') and k not in ('PYTHONPATH','BOATRACE_DASHBOARD_SESSION')};env.update(PGHOST=str(root/'socket'),PGPORT='25487',PGUSER='fixture_admin',PGDATABASE='prerace_term_fixture',PGPASSFILE=str(root/'no-passfile'),PGCONNECT_TIMEOUT='3',PYTHONDONTWRITEBYTECODE='1')
    def command(args,**kw):return subprocess.run(args,env=env,capture_output=True,text=True,timeout=kw.pop('timeout',25),**kw)
    def sql(query,*,setup=False,db='prerace_term_fixture'):
        if db not in ('postgres','prerace_term_fixture'):raise RuntimeError('Fixture DB only')
        text=query if setup else 'BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY; '+query+' ROLLBACK;'
        out=command([str(PG/'psql'),'-X','-q','-w','-A','-t','-h',str(root/'socket'),'-p','25487','-U','fixture_admin','-d',db,'-v','ON_ERROR_STOP=1'],input=text)
        if out.returncode:raise RuntimeError('Private PostgreSQL query failed')
        return out.stdout
    def record(name,passed,**detail):
        results.append({'name':name,'status':'PASS' if passed else 'FAIL',**detail});print(json.dumps(results[-1]),flush=True)
        if not passed:raise AssertionError(name)
    try:
        (root/'socket').mkdir(mode=0o700);(root/'assets').mkdir(mode=0o700);(root/'source').mkdir(mode=0o700)
        for rel in PRODUCT:
            p=root/'source'/rel;p.parent.mkdir(parents=True,exist_ok=True,mode=0o700);p.write_bytes(blobs[rel])
        out=command([str(PG/'initdb'),'-D',str(root/'pgdata'),'-U','fixture_admin','--auth-local=trust','--auth-host=reject','--encoding=UTF8','--locale=C'],timeout=45);assert out.returncode==0
        start_attempted=True;out=command([str(PG/'pg_ctl'),'-D',str(root/'pgdata'),'-l',str(root/'postgres.log'),'-o',"-c listen_addresses='' -c port=25487 -c unix_socket_directories="+str(root/'socket'),'-w','start']);assert out.returncode==0
        sql('CREATE DATABASE prerace_term_fixture;',setup=True,db='postgres')
        info=json.loads(sql("SELECT json_build_object('db',current_database(),'directory',current_setting('data_directory'),'readonly',current_setting('transaction_read_only'),'address',inet_server_addr());"))
        record('private_fixture_identity_and_readonly',info=={'db':'prerace_term_fixture','directory':str(root/'pgdata'),'readonly':'on','address':None})
        sql('CREATE SCHEMA boat_race; CREATE TABLE boat_race.racer_results(term_info text NOT NULL,player_id text NOT NULL,average_start numeric(5,3),calc_period_from date,calc_period_to date,PRIMARY KEY(term_info,player_id));',setup=True)
        def insert(term,start):
            assert re.fullmatch('[0-9]{2}(04|10)',term)
            sql("INSERT INTO boat_race.racer_results SELECT '"+term+"','fixture-racer-'||g,("+str(start)+"+g)::numeric/1000,DATE '1970-01-01',DATE '1970-01-01' FROM generate_series(1,6) g;",setup=True)
        def rows(term):
            assert re.fullmatch('[0-9]{2}(04|10)',term)
            return json.loads(sql("SELECT coalesce(json_agg(t ORDER BY player_id),'[]'::json) FROM (SELECT term_info,player_id,average_start::text,calc_period_from::text,calc_period_to::text FROM boat_race.racer_results WHERE term_info='"+term+"')t;"))
        sys.path.insert(0,str(REPO));from analysis.prerace.tests.fixture_support import bundle
        from analysis.prerace.term_contract import digest, POLICY_VERSION
        counter=0
        def compare(terms,target='2026-12-04'):
            nonlocal counter
            counter+=1;b=bundle(root/'assets',terms,target)
            for dataset in b['datasets']:
                dataset['rows']=rows(dataset['manifest']['term_info']);dataset['manifest']['row_count']=len(dataset['rows']);dataset['manifest']['rows_sha256']=digest(dataset['rows'])
            path=root/('bundle-'+str(counter)+'.json');path.write_text(json.dumps(b))
            out=command([sys.executable,'-B','-m','analysis.prerace.inspect_terms','--bundle',str(path),'--asset-root',str(root/'assets')],cwd=root/'source')
            (audit/('comparison-'+str(counter)+'.json')).write_text(json.dumps({'exit':out.returncode,'stdout':out.stdout,'stderr':out.stderr}))
            if out.returncode:raise RuntimeError('Offline product comparison failed')
            return json.loads(out.stdout)
        insert('2604',160);first=compare(('2604',))
        official=first['paths']['official-effective'];record('december2604_six_rows_without2610',official['selected_term']=='2604' and official['selected_row_count']==6 and official['data_complete'])
        record('legacy2610_missing_is_separate_from_official_readiness',first['paths']['legacy-replay']['reason']=='LEGACY_REPLAY_TERM_MISSING' and official['data_complete'])
        insert('2610',260);both=compare(('2604','2610'))
        record('published_next2610_does_not_replace_december2604',both['paths']['official-effective']['selected_term']=='2604' and both['paths']['latest-published']['selected_term']=='2610' and not both['paths']['latest-published']['effective_for_target'])
        record('legacy_and_official_vectors_distinct_not_model_predictions',both['paths']['legacy-replay']['selected_rows_sha256']!=both['paths']['official-effective']['selected_rows_sha256'],model_inference=False)
        jan=compare(('2604','2610'),'2027-01-01');record('january_first_selects2610',jan['paths']['official-effective']['selected_term']=='2610' and jan['paths']['official-effective']['data_complete'])
        invalid=command([str(PG/'psql'),'-X','-q','-w','-A','-t','-h',str(root/'socket'),'-p','25487','-U','fixture_admin','-d','prerace_term_fixture','-v','ON_ERROR_STOP=1'],input="BEGIN READ ONLY; INSERT INTO boat_race.racer_results(term_info,player_id) VALUES('2604','FORBIDDEN'); COMMIT;")
        record('read_only_sql_refuses_write_and_rows_unchanged',invalid.returncode!=0 and len(rows('2604'))==6 and len(rows('2610'))==6)
        record('no_prediction_activation_or_real_database_access',all(x['prediction_execution_allowed'] is False and x['database_writes_enabled'] is False and x['model_inference_performed'] is False for x in (first,both,jan)),real_database_connections=False,formal_prediction=False)
    except Exception as exc:
        results.append({'name':'exception','status':'FAIL','exception_type':type(exc).__name__});raise
    finally:
        cleanup={'stopped':False,'removed':False,'root':str(root)}
        if start_attempted and (root/'pgdata/postmaster.pid').exists():
            lines=(root/'pgdata/postmaster.pid').read_text().splitlines();pid=int(lines[0]);args=Path('/proc',str(pid),'cmdline').read_bytes().split(b'\0')
            if (root.stat().st_dev,root.stat().st_ino)!=identity or lines[1]!=str(root/'pgdata') or str(root/'pgdata').encode() not in args:raise RuntimeError('Retain uncertain instance for investigation')
            out=command([str(PG/'pg_ctl'),'-D',str(root/'pgdata'),'-m','fast','-w','stop']);assert out.returncode==0;cleanup['stopped']=True
        if not start_attempted or cleanup['stopped']:
            assert root.parent==Path('/tmp') and root.name.startswith('boatrace-prerace-term-') and not root.is_symlink();shutil.rmtree(root);cleanup['removed']=True
        result={'source_commit':a.source_commit,'cases':results,'cleanup':cleanup,'real_database_connections':False,'archive_decompression':'NOT_TESTED: opaque artificial bytes','real_model_inference':'NOT_TESTED: no deserialization/training'}
        (audit/'results.json').write_text(json.dumps(result,indent=2))
        print(json.dumps({'evidence':str(audit),'cases':len(results),'passed':sum(x['status']=='PASS' for x in results),'cleanup':cleanup}),flush=True)
    return 0


if __name__=='__main__':raise SystemExit(main())
