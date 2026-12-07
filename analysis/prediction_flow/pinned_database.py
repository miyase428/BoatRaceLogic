"""Post-exhibition input views over one local READ ONLY owner; outcomes stay fenced."""
import json,re
from analysis.prerace.local_database import LocalDatabase
from analysis.prerace.snapshot_contract import SCHEMA,B
from analysis.prerace.term_contract import select_term,TermError,instant
from analysis.prediction_flow.exhibition import validate_exhibition
EXCOLS=[('race_code','varchar(20)'),('entry_course','integer'),('player_id','varchar(10)'),('exhibition_time','numeric(5,2)'),('start_timing','numeric(4,2)'),('lap_time','numeric(5,2)'),('around_time','numeric(5,2)'),('straight_time','numeric(5,2)'),('exhibition_score','numeric(6,3)'),('exhibition_type','varchar(20)'),('created_date','timestamp without time zone')]

class PinnedExhibitionDatabase(LocalDatabase):
 def __init__(self,cfg,b,ex,term_mode,exported_snapshot=None,history_packages=()):
  validate_exhibition(ex,b)
  if cfg['mode']!='isolated-fixture':raise TermError('POST_FLOW_REAL_DATA_NOT_APPROVED')
  if term_mode!='legacy-replay':raise TermError('POST_MODEL_OFFICIAL_TERM_NOT_VERIFIED')
  self.b=b;self.ex=ex;self.dataset,self.term_policy=select_term(b['term_datasets'],__import__('datetime').date.fromisoformat(b['scope']['from']),instant(b['as_of']),term_mode)
  super().__init__(cfg,b['scope']['from'],exported_snapshot=exported_snapshot,history_packages=history_packages)
 def overlay_sql(self,text):
  from psycopg2 import sql
  quote=lambda value:sql.Literal(value).as_string(self.connection)
  views=[]
  for table in (*B,'racer_results','exhibition_live','race_master'):
   if not re.search(r'\bboat_race[.]'+table+r'\b',text,re.I):continue
   name='pinned_'+table
   if table in B:
    rows=self.b['tables'][table];cols=[(x['name'],x['type'])for x in SCHEMA['tables'][table]];select='SELECT * FROM boat_race.'+table+' WHERE race_date < '+quote(self.target_day)+'::date AND race_code < '+quote(self.cutoff)+' UNION ALL '
   elif table=='racer_results':rows=self.dataset['rows'];cols=[(x['name'],x['type'])for x in SCHEMA['tables'][table]];select=''
   elif table=='exhibition_live':
    cols=EXCOLS;rows=[{'race_code':self.ex['race_code'],'entry_course':x['entry_course'],'player_id':x['player_id'],**{k:x[k]for k in ['exhibition_time','start_timing','lap_time','around_time','straight_time']},'exhibition_score':None,'exhibition_type':'pinned-fixture','created_date':instant(self.ex['captured_at']).replace(tzinfo=None).isoformat()}for x in self.ex['rows']];select='SELECT * FROM boat_race.exhibition_live WHERE race_code < '+quote(self.cutoff)+' AND created_date <= '+quote(self.ex['as_of'])+'::timestamptz UNION ALL '
   else:
    cols=[('race_code','varchar(20)'),('race_day','varchar(10)'),('race_date','date'),('stadium_name','varchar(20)'),('race_number','varchar(5)')];rows=[{'race_code':x['race_code'],'race_day':x['race_date'],'race_date':x['race_date'],'stadium_name':x['stadium_name'],'race_number':str(x['race_no'])}for x in self.b['races']];select='SELECT * FROM boat_race.race_master WHERE race_code < '+quote(self.cutoff)+' AND race_date < '+quote(self.target_day)+'::date UNION ALL '
   if table in B and self.overlay[table]:
    defs=','.join('"'+key+'" '+typ for key,typ in cols);keys=SCHEMA['primary_keys'][table]
    select+='SELECT h.* FROM jsonb_to_recordset('+quote(json.dumps(self.overlay[table]))+'::jsonb) AS h('+defs+') WHERE NOT EXISTS(SELECT 1 FROM boat_race.'+table+' old WHERE '+' AND '.join('old.'+k+'=h.'+k for k in keys)+') UNION ALL '
   select+='SELECT * FROM jsonb_to_recordset('+quote(json.dumps(rows))+'::jsonb) AS row('+','.join('"'+key+'" '+typ for key,typ in cols)+')';views.append(name+' AS ('+select+')');text=re.sub(r'\bboat_race[.]'+table+r'\b',name,text,flags=re.I)
  # Never expose the mutable materialized average to a frozen post-ex input.
  if 'boat_race.exhibition_avg_6m'in text:
   avg=self.ex['venue_average']
   if avg is None:raise TermError('PINNED_VENUE_AVERAGE_MISSING')
   table='pinned_exhibition_avg_6m';views.append(table+' AS (SELECT '+quote(avg['value'])+'::numeric AS avg_exhibition_time_6m, '+quote(next(x['stadium_name']for x in self.b['races']if x['race_code']==self.ex['race_code']))+'::text AS stadium_name)');text=text.replace('boat_race.exhibition_avg_6m',table)
  text=super().overlay_sql(text)
  if not views:return text
  if re.match(r'^WITH\b',text,re.I):return 'WITH '+','.join(views)+','+text[4:]
  return 'WITH '+','.join(views)+' '+text
