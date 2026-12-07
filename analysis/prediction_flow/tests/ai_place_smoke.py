"""Explicit synthetic final-feature vectors; not a formal input adapter."""
import sys,json,hashlib,math,time,resource,socket
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]

def main():
 start=time.monotonic();expected=json.loads((ROOT/'config/prediction_flow_optional_model_hashes.json').read_text())['models'];path=ROOT/'forecast/models/ai_place_v1.joblib';assert hashlib.sha256(path.read_bytes()).hexdigest()==expected[str(path.relative_to(ROOT))]
 original=socket.socket
 class NoTCP(original):
  def __init__(self,family=socket.AF_INET,*args,**kwargs):
   if family in(socket.AF_INET,socket.AF_INET6):raise AssertionError('synthetic inference cannot access network')
   super().__init__(family,*args,**kwargs)
 socket.socket=NoTCP;sys.path.insert(0,str(ROOT/'forecast'))
 import warnings
 from sklearn.exceptions import InconsistentVersionWarning
 warnings.filterwarnings('error',category=InconsistentVersionWarning)
 from ai_place_live import calculate
 rates=[40,20,15,10,8,7];payload={'race_code':'20261205KRY01','ai_win_boats':{str(i):{'ai_rate':rates[i-1],'course':i}for i in range(1,7)},'course_by_boat':{str(i):i for i in range(1,7)},'legacy_rank_boats':[1,2,3,4,5,6],'final_predictions':{str(i):{'first_total_score':30-i,'second_score':20-i,'final3':50-i,'rate6_dec':.50-i*.01,'rate3_dec':.45-i*.01}for i in range(1,7)}}
 result=calculate(payload);assert result['status']=='ok'and len(result['boats'])==6 and len(result['combinations'])==120
 for key in ['second','third','trifecta','first_unconditional','second_unconditional','third_unconditional']:assert math.isclose(result['totals'][key],100,abs_tol=1e-7)
 print(json.dumps({'status':'PASS','input':'fully explicit artificial AI1st/final-feature vectors','real_model_sha256':expected[str(path.relative_to(ROOT))],'boats':6,'combinations':120,'totals':{k:result['totals'][k]for k in ['second','third','trifecta']},'elapsed_seconds':time.monotonic()-start,'maxrss_kib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,'formal_input_integration':False,'formal_eligible':False}));return 0
if __name__=='__main__':raise SystemExit(main())
