"""Unix-only verified READ ONLY snapshot with history-B overlays and day fences."""
from contextlib import contextmanager
from datetime import datetime
import getpass
import json
import os
from pathlib import Path
import re
from analysis.prerace.term_contract import TermError,read_json,JST
from analysis.prerace.snapshot_contract import SCHEMA,B,KEYS,validate_rows,history_diff


def validate_config(cfg):
    if not isinstance(cfg,dict)or set(cfg)!={'format','mode','socket_dir','port','database','user','data_directory','state_roots','legacy_root','max_snapshot_age_seconds'}or cfg['format']!='boatrace-prerace-local-db/v1':raise TermError('LOCAL_DB_CONFIG_REQUIRED')
    if type(cfg['max_snapshot_age_seconds'])is not int or not 1<=cfg['max_snapshot_age_seconds']<=3600:raise TermError('EXPLICIT_FRESHNESS_BUDGET')
    p=Path(cfg['socket_dir'])
    if not p.is_absolute()or not p.is_dir()or str(p.resolve())!=str(p):raise TermError('CANONICAL_UNIX_SOCKET_REQUIRED')
    if type(cfg['port'])is not int or not 1<=cfg['port']<=65535 or not isinstance(cfg['user'],str)or not cfg['user']:raise TermError('LOCAL_DB_IDENTITY_REQUIRED')
    if cfg['mode']=='analysis-readonly':
        if not isinstance(cfg['state_roots'],list)or not cfg['state_roots']or cfg['legacy_root']!=str(Path.home()/'boatrace-dashboard'):raise TermError('HISTORICAL_PENDING_GUARDS_REQUIRED')
        if str(p)!='/run/postgresql'or cfg['port']!=5432 or cfg['database']!='boatrace_analysis'or cfg['data_directory']is not None:raise TermError('ANALYSIS_IDENTITY_MISMATCH')
    elif cfg['mode']=='isolated-fixture':
        root=p.parent
        if root.parent!=Path('/tmp')or not re.fullmatch('prerace-integration-[a-f0-9]+',root.name)or root.is_symlink()or root.stat().st_uid!=os.getuid()or cfg['database']!='prerace_fixture'or cfg['port']==5432 or cfg['data_directory']!=str(root/'pgdata'):raise TermError('ISOLATED_INSTANCE_REQUIRED')
    else:raise TermError('EXPLICIT_LOCAL_MODE_REQUIRED')
    if not isinstance(cfg['state_roots'],list)or any(not isinstance(x,str)or not Path(x).is_absolute()for x in cfg['state_roots']):raise TermError('PENDING_GUARD_PATHS')
    if cfg['mode']=='isolated-fixture'and (cfg['state_roots']or cfg['legacy_root']is not None):raise TermError('FIXTURE_MUST_NOT_TOUCH_REAL_RUNTIME')
    return cfg


class ReadCursor:
    def __init__(self,owner,cursor):self.owner=owner;self.cursor=cursor
    def __getattr__(self,k):
        if k in ('executemany','callproc','copy_from','copy_to','copy_expert','connection'):raise TermError('CURSOR_ESCAPE_FORBIDDEN')
        return getattr(self.cursor,k)
    def __enter__(self):return self
    def __exit__(self,*x):self.cursor.close()
    def __iter__(self):return iter(self.cursor)
    def execute(self,query,params=None):
        if not isinstance(query,str):raise TermError('STATIC_READ_SQL_REQUIRED')
        text=query.strip().rstrip(';')
        if ';'in text or not re.match(r'^(SELECT|WITH)\b',text,re.I)or re.search(r'\b(INSERT|UPDATE|DELETE|TRUNCATE|ALTER|CREATE|DROP|COPY|CALL|DO|dblink|pg_read_file|lo_import|set_config|nextval|setval|pg_notify|pg_terminate_backend|pg_cancel_backend|pg_sleep)\b',text,re.I):raise TermError('READ_QUERY_ALLOWLIST')
        self.owner.query_count+=1
        return self.cursor.execute(self.owner.overlay_sql(text),params)


class Borrowed:
    def __init__(self,owner):self.owner=owner
    def __enter__(self):return self
    def __exit__(self,*x):return False
    def cursor(self,*a,**kw):return ReadCursor(self.owner,self.owner.connection.cursor(*a,**kw))
    def close(self):pass
    def commit(self):raise TermError('PREDICTOR_CANNOT_COMMIT')
    def rollback(self):raise TermError('PREDICTOR_CANNOT_ROLLBACK_OWNER')


class LocalDatabase:
    def __init__(self,cfg,target_day,*,history_packages=(),fixture_baseline=False,exported_snapshot=None):
        validate_config(cfg)
        if fixture_baseline and cfg['mode']!='isolated-fixture':raise TermError('BASELINE_ISOLATION_ONLY')
        self.check_barriers(cfg)
        import psycopg2
        self.cfg=cfg;self.target_day=str(target_day);self.cutoff=self.target_day.replace('-','');self.query_count=0;self.baseline=fixture_baseline;self.overlay={t:[]for t in B}
        saved={k:v for k,v in os.environ.items()if k.startswith('PG')}
        try:
            for k in saved:os.environ.pop(k,None)
            self.connection=psycopg2.connect(host=cfg['socket_dir'],hostaddr='',port=cfg['port'],dbname=cfg['database'],user=cfg['user'],passfile='/nonexistent/prerace-no-password-file',connect_timeout=5,options='-c default_transaction_read_only=on -c statement_timeout=90000 -c lock_timeout=3000 -c max_parallel_workers_per_gather=0')
        finally:os.environ.update(saved)
        try:
            self.connection.set_session(isolation_level='REPEATABLE READ',readonly=True,autocommit=False)
            with self.connection.cursor()as c:
                if exported_snapshot is not None:
                    if cfg['mode']!='isolated-fixture'or not re.fullmatch('[0-9A-Fa-f]{8}-[0-9A-Fa-f]{8}-[0-9]+',exported_snapshot):raise TermError('FIXTURE_EXPORTED_SNAPSHOT_REQUIRED')
                    c.execute('SET TRANSACTION SNAPSHOT %s',(exported_snapshot,))
                directory_expr="current_setting('data_directory')"if cfg['mode']=='isolated-fixture'else'NULL::text'
                c.execute("SELECT current_database(),current_user,inet_server_addr(),current_setting('transaction_read_only'),current_setting('transaction_isolation'),"+directory_expr+",current_setting('server_version_num')")
                db,user,addr,ro,iso,directory,version=c.fetchone()
            if db!=cfg['database']or user!=cfg['user']or addr is not None or ro!='on'or iso!='repeatable read'or int(version)//10000!=17 or (cfg['data_directory']is not None and directory!=cfg['data_directory']):raise TermError('CONNECTED_LOCAL_IDENTITY_OR_READONLY_MISMATCH')
            with self.connection.cursor()as c:
                c.execute("SELECT r.relname,a.attname,format_type(a.atttypid,a.atttypmod),a.attnotnull FROM pg_attribute a JOIN pg_class r ON r.oid=a.attrelid JOIN pg_namespace n ON n.oid=r.relnamespace WHERE n.nspname='boat_race' AND r.relname=ANY(%s) AND a.attnum>0 AND NOT a.attisdropped ORDER BY r.relname,a.attnum",(list(B)+['racer_results'],))
                connected_schema={t:[]for t in (*B,'racer_results')}
                for table,name,typ,notnull in c.fetchall():connected_schema[table].append({'name':name,'type':typ,'nullable':not notnull})
            if any(connected_schema[t]!=SCHEMA['tables'][t]for t in connected_schema):raise TermError('LOCAL_FULL_SCHEMA_MISMATCH')
            self.identity={'database':db,'user':user,'unix_socket':cfg['socket_dir'],'read_only':ro,'isolation':iso,'observed_at':datetime.now(JST).isoformat()}
            for package in history_packages:
                if package['kind']!='history_b'or package['scope']['to']>=self.target_day:raise TermError('HISTORY_OVERLAY_SCOPE')
                history_diff(package,self.read_b_scope(package['scope']))
                for t in B:self.overlay[t].extend(package['tables'][t])
            for t in B:
                seen={}
                for row in self.overlay[t]:
                    key=tuple(row[k]for k in KEYS[t])
                    if key in seen and seen[key]!=row:raise TermError('HISTORY_GENERATION_CONFLICT')
                    seen[key]=row
                self.overlay[t]=sorted(seen.values(),key=lambda row:tuple(row[k]for k in KEYS[t]));validate_rows(t,self.overlay[t])
                if self.overlay[t]:
                    old=self.read_rows(t,sorted({row['race_code']for row in self.overlay[t]}),raw=True);old={tuple(row[k]for k in KEYS[t]):row for row in old}
                    if any(tuple(row[k]for k in KEYS[t])in old and old[tuple(row[k]for k in KEYS[t])]!=row for row in self.overlay[t]):raise TermError('LOCAL_BASELINE_CHANGED_AFTER_HISTORY_ACCEPTANCE')
        except BaseException:self.connection.close();raise
    @staticmethod
    def check_barriers(cfg):
        if cfg['mode']=='isolated-fixture':return
        import sys
        base=Path(__file__).resolve().parents[2];sys.path[:0]=[str(base/'analysis/dashboard'),str(base/'analysis')]
        from dashboard_execution import assert_execution_clear,assert_legacy_clear
        release_root=Path.home()/'boatrace-dashboard-releases'
        configured=[Path(x)for x in cfg['state_roots']]
        if any(release_root not in p.parents or p.name!='state'or p.parent.name!='runtime'for p in configured):raise TermError('REAL_RELEASE_GUARDS_REQUIRED')
        detected=list(release_root.glob('*/runtime/state'))if release_root.is_dir()else[]
        for p in sorted(set(configured+detected)):
            if not p.is_absolute()or p.is_symlink()or not p.is_dir():raise TermError('PENDING_GUARD_DIRECTORY_REQUIRED')
            assert_execution_clear({'state':p})
        assert_legacy_clear(cfg['legacy_root'])
    def close(self):
        if not self.connection.closed:self.connection.rollback();self.connection.close()
    def __enter__(self):return self
    def __exit__(self,*x):
        try:
            if x[0]is None:self.check_barriers(self.cfg)
        finally:self.close()
    def borrow(self):return Borrowed(self)
    def overlay_sql(self,text):
        if self.baseline:return text
        from psycopg2 import sql
        views=[];replacements={}
        all_tables=(*B,'race_master','race_result_detail','race_payouts','exhibition_live')
        for t in all_tables:
            if not re.search(r'\bboat_race\.'+t+r'\b',text,re.I):continue
            alias='prerace_fenced_'+t;replacements[t]=alias
            if t in B:
                select='SELECT * FROM boat_race.'+t+' WHERE race_date < '+sql.Literal(self.target_day).as_string(self.connection)+'::date AND race_code < '+sql.Literal(self.cutoff).as_string(self.connection)
                if self.overlay[t]:
                    defs=','.join('"'+c['name']+'" '+c['type']for c in SCHEMA['tables'][t]);raw=sql.Literal(json.dumps(self.overlay[t])).as_string(self.connection);keys=KEYS[t]
                    select+=' UNION ALL SELECT x.* FROM jsonb_to_recordset('+raw+'::jsonb) AS x('+defs+') WHERE NOT EXISTS (SELECT 1 FROM boat_race.'+t+' base WHERE '+' AND '.join('base.'+k+'=x.'+k for k in keys)+')'
            else:
                select='SELECT * FROM boat_race.'+t+' WHERE race_code < '+sql.Literal(self.cutoff).as_string(self.connection)
                if t=='race_master':select+=' AND race_date < '+sql.Literal(self.target_day).as_string(self.connection)+'::date'
                if t=='exhibition_live':select+=' AND created_date <= '+sql.Literal(self.identity['observed_at']).as_string(self.connection)+'::timestamptz'
            views.append(alias+' AS ('+select+')')
        if not views:return text
        for t,alias in replacements.items():text=re.sub(r'\bboat_race\.'+t+r'\b',alias,text,flags=re.I)
        if re.match(r'^WITH\s+RECURSIVE\b',text,re.I):raise TermError('UNSUPPORTED_RECURSIVE_PREDICTOR_QUERY')
        if re.match(r'^WITH\b',text,re.I):return 'WITH '+','.join(views)+','+text[4:]
        return 'WITH '+','.join(views)+' '+text
    def read_b_scope(self,scope):
        from datetime import date,timedelta
        lo=date.fromisoformat(scope['from']);hi=date.fromisoformat(scope['to'])
        if not lo<=hi or (hi-lo).days>=31:raise TermError('BASELINE_RANGE_BUDGET')
        begin=lo.strftime('%Y%m%d');end=(hi+timedelta(days=1)).strftime('%Y%m%d');out={}
        for table in B:
            cols=SCHEMA['tables'][table];expr=','.join('"'+c['name']+'"'+('::text'if c['type'].startswith('numeric')or c['type']=='date'else'')+' AS "'+c['name']+'"'for c in cols)
            query='SELECT '+expr+' FROM boat_race.'+table+' WHERE race_date BETWEEN %s::date AND %s::date OR (race_code >= %s AND race_code < %s) ORDER BY '+','.join(KEYS[table])+' LIMIT 20001'
            with self.connection.cursor()as c:c.execute(query,(str(lo),str(hi),begin,end));out[table]=[dict(zip([x['name']for x in cols],row))for row in c.fetchall()]
            validate_rows(table,out[table])
        return out

    def read_rows(self,table,codes,*,raw=False):
        if table not in (*B,'racer_results'):raise TermError('READ_TABLE_ALLOWLIST')
        cols=SCHEMA['tables'][table];expr=','.join('"'+c['name']+'"'+('::text'if c['type'].startswith('numeric')or c['type']=='date'else'')+' AS "'+c['name']+'"'for c in cols)
        key='player_id'if table=='racer_results'else'race_code';query='SELECT '+expr+' FROM boat_race.'+table+' WHERE '+key+'=ANY(%s) ORDER BY '+','.join(KEYS[table])
        cursor=self.connection.cursor()if raw else self.borrow().cursor()
        with cursor as c:c.execute(query,(codes,));rows=[dict(zip([col['name']for col in cols],row))for row in c.fetchall()]
        validate_rows(table,rows);return rows
