"""Explicit, bounded local READ ONLY baseline export; never contact production."""
import argparse,json,sys
from datetime import date,timedelta
from pathlib import Path
from analysis.prerace.term_contract import read_json,TermError,digest
from analysis.prerace.local_database import LocalDatabase
from analysis.prerace.generation_store import write_new

def main():
 p=argparse.ArgumentParser();p.add_argument('--db-config',required=True);p.add_argument('--from',dest='lo',required=True);p.add_argument('--to',dest='hi',required=True);p.add_argument('--output',required=True);a=p.parse_args()
 try:
  scope={'from':a.lo,'to':a.hi}
  with LocalDatabase(read_json(a.db_config),date.fromisoformat(a.hi)+timedelta(days=1))as db:rows=db.read_b_scope(scope);identity=db.identity
  out=Path(a.output);write_new(out,rows);write_new(out.with_name(out.name+'.provenance.json'),{'scope':scope,'database':identity,'sha256':digest(rows),'counts':{t:len(x)for t,x in rows.items()},'source':'local-read-only'})
  print(json.dumps({'status':'baseline_exported','sha256':digest(rows),'counts':{t:len(x)for t,x in rows.items()}}));return 0
 except Exception as e:print(json.dumps({'status':'held','reason':str(e)if isinstance(e,TermError)else type(e).__name__}),file=sys.stderr);return 2
if __name__=='__main__':raise SystemExit(main())
