"""Immutable current-input/history-B contract. No DB/network/write operations."""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re
from analysis.prerace.term_contract import TermError, canonical, digest, day, instant, validate_manifest, JST

ROOT=Path(__file__).resolve().parents[2]
SCHEMA=json.loads((ROOT/'config/prerace_input_schema_v1.json').read_text())
B=('race_entry','player_stats','engine_specs')
KEYS=SCHEMA['primary_keys']
CODE=re.compile(r'([0-9]{8})([A-Z]{3})(0[1-9]|1[0-2])')


def fail(code):raise TermError(code)

def code_day(code):
    if not isinstance(code,str) or not CODE.fullmatch(code):fail('INVALID_RACE_CODE')
    try:return date.fromisoformat(code[:4]+'-'+code[4:6]+'-'+code[6:8])
    except ValueError:fail('INVALID_RACE_CODE_DATE')


def validate_rows(table,rows):
    cols=SCHEMA['tables'][table]
    if not isinstance(rows,list) or len(rows)>20000:fail('ROW_BUDGET')
    seen=set();last=None
    for row in rows:
        if not isinstance(row,dict) or set(row)!={c['name'] for c in cols}:fail('FULL_COLUMN_SCHEMA_MISMATCH')
        for col in cols:
            v=row[col['name']];typ=col['type']
            if v is None:
                if not col['nullable']:fail('NULL_CONSTRAINT')
                continue
            if typ in ('integer','smallint','bigint'):
                bits={'smallint':16,'integer':32,'bigint':64}[typ]
                if type(v)is not int or not -(2**(bits-1))<=v<2**(bits-1):fail('INTEGER_TYPE_OR_RANGE')
            elif typ.startswith('numeric'):
                if not isinstance(v,str) or not re.fullmatch(r'-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?',v):fail('LOSSLESS_NUMERIC_STRING_REQUIRED')
                d=Decimal(v);m=re.fullmatch(r'numeric\((\d+),(\d+)\)',typ)
                if not d.is_finite():fail('NONFINITE_NUMERIC')
                if m:
                    precision,scale=map(int,m.groups());digits=len(v.lstrip('-').split('.')[0].lstrip('0'));fraction=len(v.split('.')[1]) if '.'in v else 0
                    if digits>precision-scale or fraction>scale:fail('NUMERIC_PRECISION_SCALE')
            elif typ=='date':day(v)
            else:
                if not isinstance(v,str) or '\x00'in v:fail('TEXT_TYPE')
                m=re.fullmatch(r'character varying\((\d+)\)',typ)
                if m and len(v)>int(m.group(1)):fail('TEXT_LENGTH')
        key=tuple(row[k] for k in KEYS[table])
        if any(v is None for v in key) or key in seen:fail('PRIMARY_KEY_DUPLICATE_OR_MISSING')
        if last is not None and key<last:fail('PRIMARY_KEY_ORDER')
        seen.add(key);last=key
    return rows


def validate_package(p,asset_root=None):
    required={'format','kind','event_id','scope','captured_at','as_of','source_snapshot_id','tables','races','term_datasets'}
    if not isinstance(p,dict)or set(p)!=required or p['format']!='boatrace-prerace-input/v1':fail('INPUT_CONTRACT_FORMAT')
    if p['kind'] not in ('current_inputs','history_b') or not re.fullmatch('[a-f0-9]{32}',p['event_id']):fail('INPUT_KIND_OR_EVENT')
    if not isinstance(p['source_snapshot_id'],str)or not re.fullmatch('[A-Za-z0-9_-]{1,100}',p['source_snapshot_id']):fail('SOURCE_SNAPSHOT_REQUIRED')
    if set(p['scope'])!={'from','to'}:fail('SCOPE_FIELDS')
    lo,hi=day(p['scope']['from']),day(p['scope']['to']);asof=instant(p['as_of']);captured=instant(p['captured_at'])
    if not lo<=hi or (hi-lo).days>=31 or captured>asof:fail('SCOPE_OR_OBSERVATION_TIME')
    if p['kind']=='current_inputs' and (lo!=hi or hi!=asof.astimezone(JST).date()):fail('CURRENT_DAY_SCOPE')
    if p['kind']=='history_b' and hi>=asof.astimezone(JST).date():fail('HISTORY_MUST_BE_PAST')
    if set(p['tables'])!=set(B):fail('B_TABLE_ALLOWLIST')
    for t in B:validate_rows(t,p['tables'][t])
    if not isinstance(p['races'],list)or len(p['races'])>288:fail('CATALOG_BUDGET')
    catalog={};readiness={}
    for row in p['races']:
        fields={'race_code','race_date','venue','stadium_name','race_no','status','scheduled_lanes','withdrawn_lanes','deadline_at','published_at','fetched_at','source_reference'}
        if not isinstance(row,dict)or set(row)!=fields:fail('CATALOG_SCHEMA')
        code=row['race_code'];d=code_day(code)
        if not isinstance(row['stadium_name'],str)or not row['stadium_name']or len(row['stadium_name'])>20:fail('STADIUM_NAME_REQUIRED')
        if row['venue']not in SCHEMA['place_codes']or not lo<=d<=hi or str(d)!=row['race_date']or code[8:11]!=row['venue']or int(code[-2:])!=row['race_no']or code in catalog:fail('CATALOG_IDENTITY')
        if row['status']not in ('scheduled','cancelled'):fail('RACE_STATUS')
        lanes=row['scheduled_lanes'];withdrawn=row['withdrawn_lanes']
        if lanes!=[1,2,3,4,5,6]or not isinstance(withdrawn,list)or any(type(x)is not int for x in withdrawn)or withdrawn!=sorted(set(withdrawn))or not set(withdrawn)<=set(lanes):fail('WITHDRAWAL_METADATA')
        deadline=instant(row['deadline_at']);published=instant(row['published_at']);fetched=instant(row['fetched_at'])
        if deadline.astimezone(JST).date()!=d or not published<=fetched<=captured or not isinstance(row['source_reference'],str)or not row['source_reference']:fail('DEADLINE_OR_SOURCE_PROVENANCE')
        catalog[code]=row;readiness[code]={'six_boat_eligible':row['status']=='scheduled'and not withdrawn,'before_deadline':asof<deadline,'input_phase':'pre_exhibition_features','strict_exhibition_publication_proven':False}
    grouped={}
    for row in p['tables']['race_entry']:
        code=row['race_code'];d=code_day(code)
        if code not in catalog or str(d)!=row['race_date']or not lo<=d<=hi or row['stadium_code']!=code[8:11]or not 1<=row['lane_number']<=6:fail('ENTRY_SCOPE_DATE_OR_ORPHAN')
        grouped.setdefault(code,[]).append(row)
    expected_ps=set();expected_es=set()
    for code,meta in catalog.items():
        rows=grouped.get(code,[]);observed={x['lane_number']for x in rows};active=set(meta['scheduled_lanes'])-set(meta['withdrawn_lanes'])
        if meta['status']=='scheduled'and not active<=observed:fail('ACTIVE_BOAT_MISSING')
        if len({x['player_id']for x in rows})!=len(rows)or len({x['motor_number']for x in rows})!=len(rows):fail('ENTRY_ASSIGNMENT_CONFLICT')
        for row in rows:expected_ps.add((code,row['player_id']));expected_es.add((code,row['motor_number']))
    if {tuple(x[k]for k in KEYS['player_stats'])for x in p['tables']['player_stats']}!=expected_ps or {tuple(x[k]for k in KEYS['engine_specs'])for x in p['tables']['engine_specs']}!=expected_es:fail('B_TABLE_SET_INTEGRITY')
    by_ps={(x['race_code'],x['player_id']):x for x in p['tables']['player_stats']};by_es={(x['race_code'],x['motor_number']):x for x in p['tables']['engine_specs']}
    for code,rows in grouped.items():
        for e in rows:
            ps=by_ps[(code,e['player_id'])];es=by_es[(code,e['motor_number'])]
            if any(x['race_date']!=e['race_date']or x['stadium_code']!=e['stadium_code'] for x in (ps,es))or es['boat_number']!=e['boat_number']:fail('B_JOIN_DATE_OR_BOAT_CONFLICT')
    if not isinstance(p['term_datasets'],list)or len(p['term_datasets'])>8:fail('TERM_CATALOG_BUDGET')
    for dataset in p['term_datasets']:
        if set(dataset)!={'manifest','rows'}or asset_root is None:fail('TERM_EVIDENCE_REQUIRED')
        validate_rows('racer_results',dataset['rows']);validate_manifest(dataset['manifest'],dataset['rows'],asset_root)
        if dataset['manifest']['schema']!=SCHEMA['tables']['racer_results']:fail('FULL_RACER_SCHEMA_REQUIRED')
    return {'package_sha256':digest(p),'readiness':readiness,'counts':{t:len(p['tables'][t])for t in B},'prediction_execution_allowed':False}


def history_diff(package,baseline):
    if package['kind']!='history_b'or set(baseline)!=set(B):fail('HISTORY_BASELINE_REQUIRED')
    lo,hi=day(package['scope']['from']),day(package['scope']['to']);entry_codes=set()
    for t in B:
        validate_rows(t,baseline[t])
        for row in baseline[t]:
            d=code_day(row['race_code'])
            if not lo<=d<=hi or str(d)!=row['race_date']:fail('BASELINE_SCOPE_OR_DATE_AMBIGUOUS')
            if t=='race_entry':entry_codes.add(row['race_code'])
    if any(x['race_code']not in entry_codes for t in B[1:]for x in baseline[t]):fail('BASELINE_ORPHAN_REQUIRES_REVIEW')
    result={}
    for t in B:
        old={tuple(x[k]for k in KEYS[t]):x for x in baseline[t]};new={tuple(x[k]for k in KEYS[t]):x for x in package['tables'][t]}
        result[t]={'same':sum(old[k]==new[k]for k in old.keys()&new.keys()),'insert':len(new.keys()-old.keys()),'changed':sum(old[k]!=new[k]for k in old.keys()&new.keys()),'destination_only':len(old.keys()-new.keys())}
    if any(v['changed']or v['destination_only']for v in result.values()):fail('HISTORY_CHANGED_OR_DESTINATION_ONLY')
    return result
