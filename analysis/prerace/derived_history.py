"""Prepare deterministic derived generations; never update existing fact tables."""
from datetime import datetime
import importlib
import re
from pathlib import Path
from analysis.prerace.term_contract import TermError,digest
from analysis.prerace.model_runtime import ROOT,install_local_io


def race_fact_rows(db):
    source=(ROOT/'analysis/rebuild_race_history_fact.php').read_text()
    block=re.search(r'\$insertSql = <<<SQL\n(.*?)\nSQL;',source,re.S).group(1)
    before,after=block.split('INSERT INTO {$table}',1);start=after.index('\nSELECT\n');select=before+after[start+1:]
    from psycopg2 import sql
    select=select.replace('now()',sql.Literal(db.identity['observed_at']).as_string(db.connection)+'::timestamptz AS rebuilt_at')
    with db.borrow().cursor()as c:
        c.execute(select);names=[x.name for x in c.description];rows=[dict(zip(names,row))for row in c.fetchall()]
    return [{k:v.isoformat()if isinstance(v,datetime)else str(v)if hasattr(v,'isoformat')else v for k,v in row.items()}for row in rows]


class MemoryCursor:
    def __init__(self,owner):self.owner=owner;self.connection=self
    def __enter__(self):return self
    def __exit__(self,*x):pass
    def execute(self,query,params=None):
        if query.strip()=='ANALYZE boat_race.sum_history_fact':return
        if query.strip()!='DELETE FROM boat_race.sum_history_fact WHERE place_code = %s'or params!=(self.owner.place,):raise TermError('UNREVIEWED_DERIVED_WRITE_REQUEST')
        self.owner.rows=[]


class MemoryFactConnection:
    def __init__(self,db,place):self.db=db;self.place=place;self.rows=[];self.commits=0
    def cursor(self,*args,**kwargs):
        return self.db.borrow().cursor(*args,**kwargs)if kwargs.get('name')else MemoryCursor(self)
    def commit(self):self.commits+=1
    def rollback(self):self.rows=[]


def sum_fact_rows(db,place):
    install_local_io(db)
    configured=importlib.import_module('rebuild_sum_history_fact_configured');module=configured.full
    from psycopg2 import extras
    previous=extras.execute_values
    sink=MemoryFactConnection(db,place)
    def collect(cursor,query,args,page_size=5000,**_):
        if not isinstance(cursor,MemoryCursor)or cursor.owner is not sink or 'INSERT INTO boat_race.sum_history_fact'not in query:raise TermError('DERIVED_SINK_ONLY')
        for row in args:
            if str(row[1])>=db.target_day:raise TermError('DERIVED_TARGET_DAY_LEAK')
            sink.rows.append(row)
    extras.execute_values=collect
    try:
        features=module.load_sum_features();cols=features[place];stats=module.rebuild_place(sink,place,cols)
    finally:extras.execute_values=previous
    keys=['race_code','race_date','place_code','course','interval_label','win','feature_signature']
    rows=[{k:str(v)if hasattr(v,'isoformat')else v for k,v in zip(keys,row)}for row in sink.rows]
    return rows,stats


def prepare_facts(db,places):
    race=race_fact_rows(db);sums=[];stats={}
    for place in places:
        rows,st=sum_fact_rows(db,place)
        for row in rows:row['rebuilt_at']=db.identity['observed_at']
        sums.extend(rows);stats[place]=st
    race.sort(key=lambda x:x['race_code']);sums.sort(key=lambda x:(x['race_code'],x['course']))
    # rebuilt_at is provenance metadata, not part of the semantic equality hash.
    semantics=[{k:v for k,v in row.items()if k!='rebuilt_at'}for row in race]
    return {'format':'boatrace-derived-history-preparation/v1','target_exclusive':db.target_day,'observed_at':db.identity['observed_at'],'race_history_fact':race,'sum_history_fact':sums,'semantic_sha256':{'race_history_fact':digest(semantics),'sum_history_fact':digest([{k:v for k,v in row.items()if k!='rebuilt_at'}for row in sums])},'sum_metrics':stats,'writes_to_existing_database':False,'ready_for_formal_prediction':False}
