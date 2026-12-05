"""Offline verified import into a new private file store; never writes a DB."""
import argparse,json,os,sys
from datetime import datetime
from pathlib import Path
from analysis.prerace.term_contract import read_json,TermError,JST
from analysis.prerace.generation_store import GenerationStore
from analysis.prerace.notices import NoticeJournal


def main():
    p=argparse.ArgumentParser();p.add_argument('--package',required=True);p.add_argument('--asset-root',required=True);p.add_argument('--store-root',required=True);p.add_argument('--scope-policy',required=True);p.add_argument('--trust',required=True);p.add_argument('--index',required=True);p.add_argument('--event',required=True);p.add_argument('--index-signature',required=True);p.add_argument('--event-signature',required=True);p.add_argument('--baseline');a=p.parse_args()
    try:
        package=read_json(a.package);store=GenerationStore(a.store_root)
        notice=NoticeJournal(store.root/'notices').observe(read_json(a.index),read_json(a.event),index_signature=a.index_signature,event_signature=a.event_signature,trust=read_json(a.trust),index_bytes=Path(a.index).read_bytes(),event_bytes=Path(a.event).read_bytes())
        if notice.fixture:raise TermError('FIXTURE_NOTICE_REQUIRES_TEST_HARNESS')
        result=store.accept(package,notice,a.asset_root,scope=read_json(a.scope_policy),baseline=read_json(a.baseline)if a.baseline else None)
        print(json.dumps(result));return 0
    except Exception as e:
        if 'store'in locals():
            from analysis.prerace.generation_store import write_new
            import secrets,re
            reason=str(e)if isinstance(e,TermError)and re.fullmatch('[A-Z_]+',str(e))else type(e).__name__
            try:write_new(store.root/'rejects'/(secrets.token_hex(16)+'.json'),{'status':'held','reason':reason,'at':datetime.now(JST).isoformat(),'database_writes':False})
            except OSError:pass
        print(json.dumps({'status':'held','reason':str(e)if isinstance(e,TermError)else type(e).__name__,'database_writes':False}),file=sys.stderr);return 2
if __name__=='__main__':raise SystemExit(main())
