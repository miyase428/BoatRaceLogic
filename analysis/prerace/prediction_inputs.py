"""Freeze prediction inputs once, preserving existing scoring/model calculations."""
from datetime import date,timedelta
from decimal import Decimal
import json
from analysis.prerace.term_contract import TermError,select_term
from analysis.prerace.snapshot_contract import validate_package


def target_entries(package,race_code,term_mode):
    target=date.fromisoformat(package['scope']['from']);asof=__import__('datetime').datetime.fromisoformat(package['as_of'])
    dataset,policy=select_term(package['term_datasets'],target,asof,term_mode);rr={row['player_id']:row for row in dataset['rows']}
    ps={(x['race_code'],x['player_id']):x for x in package['tables']['player_stats']};es={(x['race_code'],x['motor_number']):x for x in package['tables']['engine_specs']};catalog={x['race_code']:x for x in package['races']}
    if race_code not in catalog or catalog[race_code]['status']!='scheduled'or catalog[race_code]['withdrawn_lanes']:raise TermError('SIX_BOAT_MODEL_NOT_ELIGIBLE')
    if asof>=__import__('datetime').datetime.fromisoformat(catalog[race_code]['deadline_at']):raise TermError('DEADLINE_PASSED')
    rows=[]
    for e in package['tables']['race_entry']:
        if e['race_code']!=race_code:continue
        p=ps[(race_code,e['player_id'])];m=es[(race_code,e['motor_number'])];r=rr.get(e['player_id'])
        if r is None:raise TermError('REQUIRED_APPLICABLE_RACER_MISSING')
        current={'race_code':race_code,'player_id':e['player_id'],'lane_number':e['lane_number'],'course':e['lane_number']}
        for key in ['national_win_rate','national_exacta_rate','local_win_rate','local_exacta_rate']:current[key]=p[key]
        for key in ['motor_exacta_rate','boat_exacta_rate']:current[key]=m[key]
        current['average_start']=r['average_start'];current['player_name']=e['player_name'];rows.append(current)
    if len(rows)!=6:raise TermError('SIX_BOATS_REQUIRED')
    if any(any(row[k]is None for k in ['national_win_rate','local_win_rate','motor_exacta_rate','boat_exacta_rate','average_start'])for row in rows):raise TermError('PRIMARY_FEATURE_MISSING')
    return sorted(rows,key=lambda x:x['course']),dataset,policy


def basic_context(db,package,race_code,term_mode='official-effective'):
    rows,term,policy=target_entries(package,race_code,term_mode);place=race_code[8:11]
    with db.borrow().cursor()as c:
        c.execute("WITH winners AS (SELECT race_code,count(*) AS n,min(entry_course) AS course FROM boat_race.race_result_detail WHERE rank='1' AND substring(race_code,9,3)=%s GROUP BY race_code) SELECT course AS winner_course,count(*) AS wins FROM winners WHERE n=1 AND course BETWEEN1 AND6 GROUP BY course ORDER BY course".replace('BETWEEN1 AND6','BETWEEN 1 AND 6'),(place,));prior=[{'winner_course':x[0],'wins':x[1]}for x in c.fetchall()]
    histories={}
    for row in rows:
        query="SELECT re.race_code,re.lane_number,rrd.rank,rrd.entry_course AS result_course,el.entry_course AS exhibition_course FROM boat_race.race_entry re LEFT JOIN boat_race.race_result_detail rrd ON rrd.race_code=re.race_code AND rrd.player_id=re.player_id LEFT JOIN LATERAL (SELECT entry_course FROM boat_race.exhibition_live x WHERE x.race_code=re.race_code AND x.player_id=re.player_id LIMIT 1)el ON TRUE WHERE re.player_id::text=%s ORDER BY re.race_code DESC LIMIT 100"
        with db.borrow().cursor()as c:c.execute(query,(row['player_id'],));histories[row['player_id']]=[dict(zip(['race_code','lane_number','rank','result_course','exhibition_course'],x))for x in c.fetchall()]
    current=[{'race_date':package['scope']['from'],'stadium_name':next(x['stadium_name']for x in package['races']if x['race_code']==race_code),'lane_number':row['lane_number'],'player_id':row['player_id'],'player_name':row['player_name']}for row in rows]
    primary=[{'lane_number':row['lane_number'],'player_name':row['player_name'],'national_win_rate':row['national_win_rate'],'local_win_rate':row['local_win_rate'],'motor_exacta_rate':row['motor_exacta_rate'],'boat_exacta_rate':row['boat_exacta_rate'],'average_start':row['average_start']}for row in rows]
    return {'mode':'comparison-only','db_config':db.cfg,'race_code':race_code,'primary_entries':primary,'target_rows':current,'venue_prior_rows':prior,'player_history_rows':histories,'term_policy':policy,'term_info':term['manifest']['term_info']}
