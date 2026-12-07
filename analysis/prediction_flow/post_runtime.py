"""Unchanged model calculations over pinned exhibition views; no formal writer."""
import hashlib,importlib,importlib.util,io,json,sys
from contextlib import redirect_stdout
from analysis.prerace.model_runtime import ROOT,install_local_io
from analysis.prerace.term_contract import TermError

def checked_models(config):
 models=json.loads((ROOT/config).read_text())['models']
 for path,expected in models.items():
  if hashlib.sha256((ROOT/path).read_bytes()).hexdigest()!=expected:raise TermError('FLOW_MODEL_HASH_MISMATCH')
 return models

def run_post(db,b,ex,kind,place):
 install_local_io(db)
 if kind=='post_core':
  hashes=checked_models('config/prerace_post_model_hashes.json')
  from ai_winrate_live_v5 import calculate
  import ai_tenkai_live_v1 as tenkai
  win=calculate(ex['race_code']);courses={str(x['lane_number']):x['entry_course']for x in ex['rows']}
  if win.get('status')!='ok':raise TermError('POST_WIN_INPUT_INCOMPLETE')
  result=tenkai.calculate({'race_code':ex['race_code'],'ai_win_boats':win['boats'],'course_by_boat':courses,'kimarite_data':{}})
  if result.get('status')!='ok':raise TermError('TENKAI_INPUT_INCOMPLETE')
  extra=auxiliary(ex)
  return {'race_code':ex['race_code'],'auxiliary':extra,'ai_winrate':win,'tenkai':result,'models':hashes,'components':{'ai_winrate':'PASS','tenkai_v1':'PASS','ai_place2_place3':'BLOCKED_FINAL_INPUT_NOT_VERIFIED','formal_secondary_final':'BLOCKED_FORMAL_INPUT_GRAPH_NOT_VERIFIED','secondary_feature_scores':extra['secondary']['status'],'SUM_intervals':extra['sum']['status'],'slit':extra['slit']['status'],'3C_wall_4C_attack':'BLOCKED_ASOF_CONTRACT_REQUIRED'},'formal_eligible':False}
 hashes=checked_models('config/prerace_course_model_hashes.json');spec=importlib.util.spec_from_file_location('fixed_exhibition_course',ROOT/'forecast/tamagawa_center_signal_live_v1.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
 original=module.load_entries
 def only_target(day):
  rows,_=original(day)
  if ex['race_code']not in rows:raise TermError('PINNED_POST_TARGET_MISSING')
  return {ex['race_code']:rows[ex['race_code']]},1
 module.load_entries=only_target
 # Average is independently captured, never recomputed from mutable current data.
 if ex['venue_average']is None:raise TermError('PINNED_VENUE_AVERAGE_MISSING')
 module.load_avg_exhibition=lambda _:float(ex['venue_average']['value'])
 before=sys.argv;sys.argv=['fixed-exhibition',b['scope']['from'],'--place',place];capture=io.StringIO()
 try:
  with redirect_stdout(capture):status=module.main()
 finally:sys.argv=before
 if status:raise TermError('POST_COURSE_INPUT_OR_MODEL_HELD')
 payload=json.loads(capture.getvalue());path=str(module.MODEL_PATHS[place].relative_to(ROOT));return {'race_code':ex['race_code'],'course_ml':payload,'models':{path:hashes[path]},'secondary_scope':'existing course-ML secondary features; formal Web second/final not certified','formal_eligible':False}


def auxiliary(ex):
 """Use existing pure calculations; never substitute 0 for absent measurements."""
 from decimal import Decimal
 import predict_pattern
 from base_winrate_sum_compare import load_sum_features,sum_interval_label
 from analyze_tamagawa_lane4_strong_condition_second_eval import build_second_scores
 rows=[{'lane':x['lane_number'],'player_id':x['player_id'],**{k:None if x[k]is None else Decimal(x[k])for k in ['exhibition_time','start_timing','lap_time','around_time','straight_time']}}for x in ex['rows']]
 out={}
 try:
  if ex['venue_average']is None or any(x[k]is None for x in rows for k in ['exhibition_time','start_timing','lap_time','around_time','straight_time']):raise TermError('SECONDARY_REQUIRED_MEASUREMENT_MISSING')
  value=build_second_scores(rows,float(ex['venue_average']['value']))
  if value is None:raise TermError('SECONDARY_INPUT_INCOMPLETE')
  out['secondary']={'status':'PASS','value':value,'scope':'unchanged course-ML secondary feature calculation, not formal Web second/final'}
 except Exception as e:out['secondary']={'status':'HELD','reason':str(e)if isinstance(e,TermError)else type(e).__name__}
 try:
  features=load_sum_features()[ex['race_code'][8:11]]
  if any(x[name]is None for x in rows for name in features):raise TermError('SUM_REQUIRED_MEASUREMENT_MISSING')
  values=[sum(float(x[name])for name in features)for x in rows];mean=sum(values)/len(values)
  out['sum']={'status':'PASS','features':features,'raw_sum':values,'mean':mean,'intervals':[sum_interval_label(x-mean)for x in values],'scope':'existing SUM intervals only; full corrected rate chain not certified'}
 except Exception as e:out['sum']={'status':'HELD','reason':str(e)if isinstance(e,TermError)else type(e).__name__}
 before=list(sys.path)
 try:
  if any(x['start_timing']is None for x in rows):raise TermError('SLIT_REQUIRED_MEASUREMENT_MISSING')
  sys.path.insert(0,str(ROOT/'theories/course_correction'));out['slit']={'status':'PASS','value':predict_pattern.predict_pattern(ex['race_code'])}
 except Exception as e:out['slit']={'status':'HELD','reason':str(e)if isinstance(e,TermError)else type(e).__name__}
 finally:sys.path[:]=before
 return out
