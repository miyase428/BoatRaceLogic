"""Read-only replay bridge for original canonical 3C/4C cores; never activation."""
import importlib
from datetime import datetime
from pathlib import Path
from analysis.prerace.term_contract import TermError,digest,instant

CORES={
 'WALL_R':('course34_wall_live','WallRLiveInferenceCore'),
 'WALL_R_NO_STRAIGHT':('course34_wall_no_straight_live','WallRNoStraightLiveInferenceCore'),
 'ATTACK_A5':('course4_attack_a5_live','AttackA5LiveInferenceCore'),
 'ATTACK_TYPE':('course4_attack_type_live','AttackTypeLiveInferenceCore'),
 'ATTACK_TYPE_NO_STRAIGHT':('course4_attack_type_no_straight_live','AttackTypeNoStraightLiveInferenceCore'),
}
def held(signal,reason):
 return {'status':'BLOCKED','signal':signal,'reason':reason,'formal_eligible':False,'activation_allowed':False}
def compare_frozen_signal(signal,source,*,b,ex,paths=None):
 """source must be a frozen canonical-provider response, not invented features.
 No default provider may open a DB, ledger writer, snapshot capturer, or formal ledger.
 Missing artifacts/lineage are explicit holds. No expected hash override is exposed.
 """
 if signal not in CORES:raise TermError('SIGNAL_NOT_SUPPORTED')
 if source is None:return held(signal,'CANONICAL_PROVIDER_AND_FROZEN_ARTIFACTS_REQUIRED')
 if set(source)!={'format','signal','b_generation','exhibition_generation','as_of','provider','provider_sha256','training_term_policy'}:raise TermError('SIGNAL_REPLAY_SCHEMA')
 if source['format']!='boatrace-canonical-signal-replay/v1'or source['signal']!=signal or source['b_generation']!=digest(b)or source['exhibition_generation']!=digest(ex):raise TermError('SIGNAL_GENERATION_BINDING')
 if source['provider_sha256']!=digest(source['provider']):raise TermError('SIGNAL_PROVIDER_HASH')
 if instant(source['as_of'])!=instant(ex['as_of']):raise TermError('SIGNAL_ASOF_BINDING')
 if source['training_term_policy'] not in ('legacy-replay','official-effective','UNKNOWN'):raise TermError('SIGNAL_TERM_POLICY')
 provider=source['provider']
 if provider.get('mode')!='RESEARCH_REPLAY'or provider.get('race_code')!=ex['race_code']or instant(provider.get('prediction_cutoff'))!=instant(ex['as_of']):raise TermError('SIGNAL_REPLAY_SCOPE')
 if paths is not None:
  for value in paths.values():
   p=Path(value)
   if not p.is_absolute()or p.is_symlink()or not p.is_file():raise TermError('SIGNAL_PRIVATE_ARTIFACT_PATH')
 class FrozenProvider:
  def build(self,*args,**kwargs):return provider
 module,name=CORES[signal];core=getattr(importlib.import_module(module),name)(provider=FrozenProvider(),paths=paths)
 output=core.predict_research_replay(ex['race_code'],ex['as_of'])
 return {'status':'PASS'if output.get('prediction_available')else'BLOCKED','signal':signal,'value':output,'formal_eligible':False,'activation_allowed':False,'training_term_policy':source['training_term_policy'],'b_generation':digest(b),'exhibition_generation':digest(ex),'as_of':ex['as_of'],'reference_only':True,'phase':'postdeadline_reference'if instant(ex['as_of'])>=instant(ex['deadline_at'])else'isolated_before_deadline_comparison'}

def compare_frozen_attack_success(wall,a5,*,b,ex,paths=None):
 """Unchanged original composite; never fills missing upstream probabilities."""
 signal='ATTACK_SUCCESS'
 if not wall or not a5 or wall.get('status')!='PASS'or a5.get('status')!='PASS':return held(signal,'VERIFIED_WALL_AND_A5_REPLAYS_REQUIRED')
 for x,name in ((wall,'WALL_R'),(a5,'ATTACK_A5')):
  if x.get('signal')!=name or x.get('b_generation')!=digest(b)or x.get('exhibition_generation')!=digest(ex)or x.get('as_of')!=ex['as_of']or x.get('activation_allowed')is not False:raise TermError('ATTACK_SUCCESS_UPSTREAM_BINDING')
 if paths is not None:
  for value in paths.values():
   p=Path(value)
   if not p.is_absolute()or p.is_symlink()or not p.is_file():raise TermError('SIGNAL_PRIVATE_ARTIFACT_PATH')
 class FrozenCore:
  def __init__(self,x):self.x=x
  def predict_research_replay(self,*args):return self.x['value']
 from course4_attack_success_live import AttackSuccessLiveInferenceCore
 core=AttackSuccessLiveInferenceCore(wall_core=FrozenCore(wall),attack_core=FrozenCore(a5),paths=paths)
 value=core.predict_research_replay(ex['race_code'],ex['as_of'])
 return {'status':'PASS'if value.get('prediction_available')else'BLOCKED','signal':signal,'value':value,'formal_eligible':False,'activation_allowed':False,'reference_only':True}
