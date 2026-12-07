"""Versioned comparison envelopes and isolated mock-Ubuntu receiver only."""
import math,re
from analysis.prediction_flow.storage import ArtifactStore
from analysis.prerace.term_contract import TermError,digest,instant

def encoded(value):
 if isinstance(value,float):
  if not math.isfinite(value):raise TermError('RESULT_NONFINITE')
  return repr(value)
 if isinstance(value,dict):return {str(k):encoded(v)for k,v in value.items()}
 if isinstance(value,list):return [encoded(v)for v in value]
 if value is None or isinstance(value,(str,int,bool)):return value
 raise TermError('RESULT_VALUE_TYPE')

def validate_result(p):
 fields={'format','race_code','prediction_kind','phase','b_generation','exhibition_generation','input_hash','input_event','sequence','models','term_contract','executed_at','as_of','deadline_at','result','formal_eligible','hold_reasons','value_encoding','historical_sha256','recipe_sha256','model_versions'}
 if not isinstance(p,dict)or set(p)!=fields or p['format']!='boatrace-prediction-return/v1' or not re.fullmatch('[0-9]{8}[A-Z]{3}[0-9]{2}',p['race_code']):raise TermError('RESULT_SCHEMA')
 from analysis.prerace.snapshot_contract import code_day,SCHEMA
 code_day(p['race_code'])
 if p['race_code'][8:11]not in SCHEMA['place_codes']:raise TermError('RESULT_VENUE')
 if p['value_encoding']!='finite-floats-as-decimal-strings'or encoded(p['result'])!=p['result']:raise TermError('RESULT_ENCODING')
 if p['input_hash']!=digest({'b':p['b_generation'],'ex':p['exhibition_generation'],'historical':p['historical_sha256'],'recipe':p['recipe_sha256']}):raise TermError('RESULT_INPUT_BINDING')
 if p['formal_eligible']is not False or not isinstance(p['hold_reasons'],list)or not p['hold_reasons']:raise TermError('PREPARATION_CANNOT_BE_FORMAL')
 if p['prediction_kind']not in ('pre_basic','pre_course_ml','post_core','post_course_ml')or p['phase']not in ('pre_exhibition','post_exhibition','postdeadline_reference'):raise TermError('RESULT_KIND_OR_PHASE')
 for key in ['b_generation','input_hash','historical_sha256','recipe_sha256']:
  if not re.fullmatch('[a-f0-9]{64}',p[key]):raise TermError('RESULT_INPUT_HASH')
 if p['phase']=='pre_exhibition'and p['exhibition_generation']is not None:raise TermError('EXHIBITION_IN_PRE_RESULT')
 if p['phase']!='pre_exhibition'and not re.fullmatch('[a-f0-9]{64}',p['exhibition_generation']or''):raise TermError('POST_RESULT_REQUIRES_EXHIBITION')
 if type(p['sequence'])is not int or p['sequence']<0 or not re.fullmatch('[a-f0-9]{32}',p['input_event']):raise TermError('RESULT_EVENT_SEQUENCE')
 if not instant(p['as_of'])<=instant(p['executed_at']):raise TermError('RESULT_ASOF_AFTER_EXECUTION')
 if p['phase']!='postdeadline_reference'and instant(p['executed_at'])>=instant(p['deadline_at']):raise TermError('RESULT_FINISHED_AFTER_DEADLINE')
 if not isinstance(p['model_versions'],dict)or set(p['model_versions'])!=set(p['models'])or any(not isinstance(x,str)or not x for x in p['model_versions'].values()):raise TermError('RESULT_MODEL_VERSIONS')
 if not isinstance(p['models'],dict)or any(not re.fullmatch('[a-f0-9]{64}',x)for x in p['models'].values())or not p['term_contract']:raise TermError('RESULT_MODEL_OR_TERM')
 encoded(p['result']);return p

class MockUbuntu(ArtifactStore):
 def receive(self,p,*,fault=None):
  validate_result(p);identity={'race_code':p['race_code'],'prediction_kind':p['prediction_kind'],'phase':p['phase']}
  for path in(self.root/'receipts').glob('*.json'):
   receipt=__import__('analysis.prerace.term_contract',fromlist=['read_json']).read_json(path)
   if receipt['identity']==identity and receipt['sequence']<p['sequence']:
    old=self.get(receipt['sha256'])
    if instant(p['as_of'])<instant(old['as_of']):raise TermError('OLDER_RESULT_ASOF')
  return self.accept(p,identity=identity,sequence=p['sequence'],validate=validate_result,fault=fault)

def envelope(*,b,ex,kind,result,models,term,sequence,executed_at,as_of,historical_sha256,recipe_sha256,model_versions):
 code=result['race_code'];catalog=next(x for x in b['races']if x['race_code']==code)
 phase='pre_exhibition'if ex is None else'postdeadline_reference'if ex['phase']=='postdeadline_reference'else'post_exhibition'
 return validate_result({'format':'boatrace-prediction-return/v1','race_code':code,'prediction_kind':kind,'phase':phase,'b_generation':digest(b),'exhibition_generation':digest(ex)if ex else None,'historical_sha256':historical_sha256,'recipe_sha256':recipe_sha256,'model_versions':model_versions,'input_hash':digest({'b':digest(b),'ex':digest(ex)if ex else None,'historical':historical_sha256,'recipe':recipe_sha256}),'input_event':ex['event_id']if ex else b['event_id'],'sequence':sequence,'models':models,'term_contract':term,'executed_at':executed_at,'as_of':as_of,'deadline_at':catalog['deadline_at'],'result':encoded(result),'formal_eligible':False,'hold_reasons':['PREPARATION_ONLY','MODEL_TRAINING_TERM_NOT_CERTIFIED']+([str(result['reason'])[:100]]if result.get('status')=='held'and 'reason'in result else[]),'value_encoding':'finite-floats-as-decimal-strings'})
