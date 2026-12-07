"""Read-only status for disabled bridge preparation. No operational switches."""
import argparse,json,os,stat,sys
from pathlib import Path
from analysis.bridge_adapters.transport import strict
from analysis.prerace.term_contract import TermError

def main():
 p=argparse.ArgumentParser();p.add_argument('--config',required=True);p.add_argument('--status',action='store_true',required=True);p.add_argument('--root');a=p.parse_args()
 try:
  config=Path(a.config)
  if config.is_symlink()or not config.is_file():raise TermError('BRIDGE_CONFIG_REQUIRED')
  cfg=strict(config.read_bytes())
  flags=['enabled','historical_apply_enabled','prediction_enabled','production_return_enabled']
  if cfg.get('format')!='boatrace-bridge-preparation/v1'or any(cfg.get(k)is not False for k in flags):raise TermError('BRIDGE_ACTIVATION_NOT_APPROVED')
  result={'status':'disabled_preparation','analysis_ready':False,'production_connection':False,'automatic_retry':False,'source_ref':cfg['source_ref'],'flags':{k:cfg[k]for k in flags}}
  if a.root:
   root=Path(a.root);info=root.lstat()
   if root.is_symlink()or not root.is_dir()or root.resolve()!=root or info.st_uid!=os.getuid()or stat.S_IMODE(info.st_mode)!=0o700:raise TermError('BRIDGE_PRIVATE_STATUS_ROOT')
   ids=[p.stem for p in(root/'attempts').glob('*.json')]
   result['unresolved_attempts']=sum(not(root/'receipts'/(k+'.json')).exists()and not(root/'resolutions'/(k+'.json')).exists()for k in ids)
   result['unknown_queue_jobs']=sum(not(root/'jobs'/p.name).exists()for p in(root/'running').glob('*.json'))
   result['global_hold']=(root/'global-hold.json').exists()
  print(json.dumps(result));return 0
 except (OSError,ValueError,KeyError,TypeError,TermError)as e:
  print(json.dumps({'status':'held','reason':str(e)if isinstance(e,TermError)else type(e).__name__,'analysis_ready':False}),file=sys.stderr);return 2
if __name__=='__main__':raise SystemExit(main())
