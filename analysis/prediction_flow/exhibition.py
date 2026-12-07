"""Race-scoped immutable exhibition generations, independent of historical/B stores."""
from datetime import datetime
from decimal import Decimal
import re
from analysis.prerace.term_contract import TermError,digest,instant
from analysis.prediction_flow.storage import ArtifactStore
MEASUREMENTS=('exhibition_time','start_timing','lap_time','around_time','straight_time')

def validate_exhibition(p,b):
 if not isinstance(p,dict)or set(p)!={'format','event_id','source_snapshot_id','b_generation','race_code','captured_at','as_of','deadline_at','phase','rows','venue_average'}or p['format']!='boatrace-exhibition-input/v1':raise TermError('EXHIBITION_SCHEMA')
 if p['b_generation']!=digest(b)or not re.fullmatch('[a-f0-9]{32}',p['event_id']):raise TermError('EXHIBITION_B_GENERATION')
 catalog={r['race_code']:r for r in b['races']};race=catalog.get(p['race_code'])
 if race is None or race['status']!='scheduled'or p['deadline_at']!=race['deadline_at']:raise TermError('EXHIBITION_RACE_OR_DEADLINE')
 captured,asof,deadline=map(instant,[p['captured_at'],p['as_of'],p['deadline_at']])
 if not instant(b['captured_at'])<=captured<=asof or p['phase']not in ('before_deadline','postdeadline_reference'):raise TermError('EXHIBITION_CAPTURE_TIME')
 if(p['phase']=='before_deadline')!=(asof<deadline):raise TermError('EXHIBITION_PHASE')
 if not isinstance(p['source_snapshot_id'],str)or not re.fullmatch('[A-Za-z0-9_-]{1,100}',p['source_snapshot_id']):raise TermError('EXHIBITION_SOURCE_SNAPSHOT')
 entries={x['lane_number']:x for x in b['tables']['race_entry']if x['race_code']==p['race_code']};active=set(entries)-set(race['withdrawn_lanes']);seen=set();courses=set()
 if not isinstance(p['rows'],list)or len(p['rows'])>6:raise TermError('EXHIBITION_ROW_COUNT')
 for row in p['rows']:
  if set(row)!={'lane_number','player_id','entry_course','observed_at','nonpublic_fields',*MEASUREMENTS}:raise TermError('EXHIBITION_ROW_SCHEMA')
  lane=row['lane_number'];course=row['entry_course']
  if type(lane)is not int or lane not in entries or lane in seen or entries[lane]['player_id']!=row['player_id']or type(course)is not int or not 1<=course<=6 or course in courses:raise TermError('EXHIBITION_PARTICIPANT_OR_COURSE')
  if not instant(b['captured_at'])<=instant(row['observed_at'])<=captured:raise TermError('EXHIBITION_OBSERVATION')
  hidden=row['nonpublic_fields']
  if not isinstance(hidden,list)or hidden!=sorted(set(hidden))or not set(hidden)<=set(MEASUREMENTS):raise TermError('EXHIBITION_PUBLICATION_METADATA')
  for name in MEASUREMENTS:
   value=row[name]
   if name in hidden and value is not None:raise TermError('NONPUBLIC_VALUE_PRESENT')
   if value is not None:
    if not isinstance(value,str)or not re.fullmatch(r'-?(?:0|[1-9][0-9]*)(?:[.][0-9]{1,3})?',value)or not Decimal(value).is_finite():raise TermError('EXHIBITION_NUMERIC')
    if name!='start_timing'and not Decimal('0')<Decimal(value)<Decimal('200'):raise TermError('EXHIBITION_VALUE_RANGE')
    if name=='start_timing'and not Decimal('-1')<=Decimal(value)<=Decimal('2'):raise TermError('EXHIBITION_START_RANGE')
  seen.add(lane);courses.add(course)
 if seen!=active:raise TermError('EXHIBITION_ACTIVE_SET')
 avg=p['venue_average']
 if avg is not None:
  if set(avg)!={'value','observed_at','source_reference'}or not isinstance(avg['value'],str)or not re.fullmatch('[0-9]+([.][0-9]+)?',avg['value'])or not 0<Decimal(avg['value'])<100 or instant(avg['observed_at'])>asof or not avg['source_reference']:raise TermError('EXHIBITION_AVERAGE_PROVENANCE')
 return {'sha256':digest(p),'active_boats':len(active),'missing':{str(row['lane_number']):[n for n in MEASUREMENTS if row[n]is None]for row in p['rows']},'formal_eligible':False}

class ExhibitionStore(ArtifactStore):
 def receive(self,p,b,notice,*,fault=None):
  validate_exhibition(p,b)
  if notice.state!='prediction_inputs_ready'or notice.package_sha256!=digest(p)or notice.event_id!=p['event_id']or notice.source_snapshot_id!=p['source_snapshot_id']or notice.scope!={'from':p['race_code'][:4]+'-'+p['race_code'][4:6]+'-'+p['race_code'][6:8],'to':b['scope']['to']}:raise TermError('EXHIBITION_NOTICE_BINDING')
  return self.accept(p,identity={'kind':'exhibition','race_code':p['race_code'],'producer':notice.producer},sequence=notice.sequence,validate=lambda x:validate_exhibition(x,b),fault=fault)
