"""Read-only delegation plans. Existing STEP7-A is the only future writer."""
from datetime import date,timedelta
import sys
from pathlib import Path
from analysis.prerace.term_contract import TermError,digest,day
from analysis.prerace.snapshot_contract import history_diff,validate_package
ROOT=Path(__file__).resolve().parents[2]

def _legacy():
 for path in (str(ROOT/'analysis'),str(ROOT/'analysis/dashboard')):
  if path not in sys.path:sys.path.insert(0,path)
 from dashboard_daily_policy import classify
 from dashboard_diff_engine import plan
 return classify,plan

def historical_plan(*,target_day,source,destination,notice,limits,today,permit_path):
 if set(limits)!={'from','to','max_rows_per_day','max_days'}or type(limits['max_days'])is not int or not 1<=limits['max_days']<=7 or type(limits['max_rows_per_day'])is not int or not 1<=limits['max_rows_per_day']<=20000:raise TermError('DELEGATION_LIMITS')
 d=day(target_day)
 if d>=day(today)or not day(limits['from'])<=d<=day(limits['to'])or(day(limits['to'])-day(limits['from'])).days>=limits['max_days']:raise TermError('DELEGATION_DATE_SCOPE')
 if notice.state!='historical_results_ready'or day(notice.scope['to'])<d:raise TermError('DELEGATION_ACQUISITION_NOT_READY')
 classify,plan=_legacy();comparison=plan(target_day,source,destination)
 counts={t:{'source':len(source[t]),'destination':len(destination[t]),'insert':len(v['insert']),'changed':len(v['changed']),'destination_only':len(v['destination_only']),'same':v['same']}for t,v in comparison['tables'].items()}
 state=classify({'counts':counts})
 if sum(v['insert']for v in counts.values())>limits['max_rows_per_day']:raise TermError('DELEGATION_ROW_BUDGET')
 if state=='empty_unconfirmed':raise TermError('DELEGATION_EMPTY_NOT_COMPLETE')
 if not Path(permit_path).is_absolute():raise TermError('DELEGATION_EXPLICIT_PERMIT')
 return {'format':'boatrace-historical-delegation-plan/v1','date':target_day,'state':state,'counts':counts,'source_sha256':digest(source),'destination_sha256':digest(destination),'acquisition_event':notice.event_id,'notice_package_sha256':notice.package_sha256,'command':['python3','-B',str(ROOT/'analysis/dashboard/dashboard_execution.py'),'--permit',str(permit_path)],'execution_enabled':False,'analysis_ready':False,'required_existing_locks':6,'requires_verified_single_source_snapshot':True}

def verify_committed_receipts(plan,*,execution,product,post_source,post_destination,pending=False):
 if pending:raise TermError('DELEGATION_UNRESOLVED_COMMIT')
 if execution.get('mode')!='apply'or execution.get('status')!='sync_success'or execution.get('date')!=plan['date']:raise TermError('DELEGATION_NOT_COMMITTED')
 result=execution.get('result',{})
 if result.get('status')!='sync_success'or result.get('date')!=plan['date']or product.get('event')!='sync_success'or product.get('verified')is not True or product.get('attempt_id')!=result.get('attempt_id')or product.get('date')!=plan['date']:raise TermError('DELEGATION_PRODUCT_RECEIPT')
 classify,compare=_legacy()
 try:check=compare(plan['date'],post_source,post_destination)
 except (ValueError,KeyError,TypeError)as e:raise TermError('DELEGATION_POST_AUDIT_SCHEMA')from e
 if digest(post_source)!=plan['source_sha256']or post_source!=post_destination or check['requires_review']:raise TermError('DELEGATION_POST_AUDIT')
 return {'commit_evidence_consistent':True,'analysis_ready':False,'operational_authority_still_disabled':True,'date':plan['date'],'post_all_columns_sha256':digest(post_source),'proof_sha256':digest({'execution':execution,'product':product})}

class DisabledHistoricalExecutor:
 def execute(self,_plan):raise TermError('REAL_HISTORICAL_DELEGATION_NOT_APPROVED')

def history_overlay_plan(package,baseline,assets):
 validate_package(package,assets);diff=history_diff(package,baseline)
 return {'kind':'immutable_history_overlay','scope':package['scope'],'sha256':digest(package),'diff':diff,'database_write':False,'activation':False}

def history_windows(*,start='2026-11-29',through,today,days_per_package=7,max_packages=5):
 if type(days_per_package)is not int or not 1<=days_per_package<=7 or type(max_packages)is not int or not 1<=max_packages<=5:raise TermError('HISTORY_DELIVERY_BUDGET')
 lo,hi=day(start),day(through)
 if lo<date(2026,11,29)or hi>=day(today)or hi<lo:raise TermError('HISTORY_DELIVERY_SCOPE')
 result=[]
 while lo<=hi:
  end=min(hi,lo+timedelta(days=days_per_package-1));result.append({'from':str(lo),'to':str(end),'max_rows_per_table':20000,'max_bytes':16*1024*1024,'action':'audit_then_new_immutable_overlay'})
  lo=end+timedelta(days=1)
 if len(result)>max_packages:raise TermError('HISTORY_DELIVERY_REQUIRES_SEPARATE_BACKFILL_APPROVAL')
 return result
