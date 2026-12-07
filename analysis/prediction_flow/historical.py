"""READ ONLY fixture bridge to unchanged STEP7-A diff classification."""
import json,sys
from datetime import date,timedelta
from pathlib import Path
from analysis.prerace.term_contract import digest,TermError
TABLES=('race_master','race_result_detail','race_payouts')
KEYS={'race_master':('race_code',),'race_result_detail':('race_code','lane_number'),'race_payouts':('race_code',)}

def capture_day(db,day):
 start=date.fromisoformat(day);end=start+timedelta(days=1);out={}
 for table in TABLES:
  query='SELECT to_jsonb(t)::text FROM boat_race.'+table+' t WHERE race_code >= %s AND race_code < %s ORDER BY '+','.join(KEYS[table])
  with db.borrow().cursor()as c:c.execute(query,(start.strftime('%Y%m%d'),end.strftime('%Y%m%d')));out[table]=[x[0]for x in c.fetchall()]
 return out

def audit_day(db,day,source):
 if db.cfg['mode']!='isolated-fixture':raise TermError('HISTORICAL_FLOW_APPLY_NOT_APPROVED')
 sys.path[:0]=[str(Path(__file__).resolve().parents[1]/'dashboard'),str(Path(__file__).resolve().parents[1])]
 from dashboard_daily_policy import classify
 target=capture_day(db,day);counts={}
 for table in TABLES:
  maps=[]
  for rows in [source[table],target[table]]:
   parsed=[json.loads(x)for x in rows];mapped={tuple(x[k]for k in KEYS[table]):x for x in parsed}
   if len(mapped)!=len(parsed):raise TermError('HISTORICAL_PRIMARY_DUPLICATE')
   maps.append(mapped)
  old,new=maps;shared=old.keys()&new.keys();counts[table]={'source':len(old),'destination':len(new),'same':sum(old[k]==new[k]for k in shared),'insert':len(old.keys()-new.keys()),'changed':sum(old[k]!=new[k]for k in shared),'destination_only':len(new.keys()-old.keys())}
 master={json.loads(x)['race_code']for x in target['race_master']}
 if any(json.loads(x)['race_code']not in master for t in TABLES[1:]for x in target[t]):raise TermError('HISTORICAL_ORPHAN')
 if any(json.loads(x).get('race_date')!=day for x in target['race_master']):raise TermError('HISTORICAL_DATE_AMBIGUOUS')
 result={'counts':counts};state=classify(result)
 return {'state':state,'counts':counts,'date':day,'source_sha256':digest(source),'target_sha256':digest(target),'mode':'read_only_audit','sync_success_recorded':False}
