#!/usr/bin/env python3
"""Bounded JST daily reconciliation; default is read-only, apply requires a manifest."""
import argparse
import fcntl
import json
import hashlib
import os
import signal
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import dashboard_sync_range as sync_range
from dashboard_state import write_state
from dashboard_runtime import configure, runtime_guard, manifest_path, assert_clear
from dashboard_files import entry_lock
from dashboard_process import run_owned

ROOT=Path(__file__).resolve().parent
OUT = None
STATE = None
CONFIG = None
PATHS = None
CONFIG_PATH = None

def configure_runtime(path):
    global CONFIG, PATHS, CONFIG_PATH, OUT, STATE
    sync_range.configure_runtime(path)
    CONFIG, PATHS, CONFIG_PATH = sync_range.CONFIG, sync_range.PATHS, sync_range.CONFIG_PATH
    OUT = PATHS['snapshots']
    STATE = PATHS['state']

ANCHOR=date(2026,11,28)
JST=ZoneInfo('Asia/Tokyo')

def range_command(days, manifest, manifest_digest=None):
    return [CONFIG['executables']['python'],str(ROOT/'dashboard_sync_range.py'),
            '--config',CONFIG_PATH,'--config-sha256',sync_range.CONFIG_DIGEST,'--from',days[0],'--to',days[-1],
            '--manifest-sha256',manifest_digest or hashlib.sha256(sync_range.secure_read(manifest,private=True)).hexdigest(),'--apply','--manifest',manifest]

def bounds(today,history_audit=False):
    end=today-timedelta(days=1)
    start=today-timedelta(days=30)
    if not history_audit:
        start=max(ANCHOR,start)
    return start,end

def classify(counts):
    if any(v['changed'] or v['destination_only'] for v in counts.values()):
        return 'review_required'
    if counts['race_master']['source']==0:
        return 'empty_unconfirmed'
    if any(v['insert'] for v in counts.values()):
        return 'needs_insert'
    return 'verified_equal'

def record(event,**fields):
    path=STATE/'daily-events.jsonl'
    with path.open('a',encoding='utf-8') as f:
        os.chmod(path,0o600)
        f.write(json.dumps({'time':datetime.now(JST).isoformat(),'event':event,**fields},ensure_ascii=False)+'\n')
        f.flush(); os.fsync(f.fileno())

def scan(days,run=None,report=None):
    if run is None: run=sync_range.invoke
    assert_clear(PATHS)
    results=[]
    for day in days:
        if (STATE/('commit-pending-'+day+'.json')).exists():
            raise RuntimeError('未解決のコミット保留記録: '+day)
        result=run(day,'dry-run')
        state=classify(result['counts'])
        if state=='review_required':
            raise RuntimeError('変更または削除候補: '+day)
        entry={'date':day,'state':state,'counts':result['counts'],'sha256':result['sha256'],'snapshot':result['snapshot'],'under_6':result['under_6']}
        results.append(entry)
        if report: report(entry)
    return results

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--config',required=True)
    parser.add_argument('--dry-run',action='store_true')
    parser.add_argument('--audit-30',action='store_true',help='2026-11-28より前を含め、直近30日を読取り照合')
    parser.add_argument('--apply-manifest',help='別途承認済みの範囲マニフェストを適用')
    args=parser.parse_args()
    if args.apply_manifest and (args.dry_run or args.audit_30): parser.error('反映とdry-runは同時指定できません')
    if not args.apply_manifest and not args.dry_run: parser.error('--dry-run または --apply-manifest を指定してください')
    try:
        configure_runtime(args.config)
        assert_clear(PATHS)
        runtime_guard()
    except (ValueError, OSError, RuntimeError) as exc:
        print(str(exc),file=sys.stderr);return 1
    if not OUT.is_dir() or OUT.is_symlink(): parser.error('同期出力先が不正です')
    os.umask(0o077);STATE.mkdir(mode=0o700,exist_ok=True)
    if STATE.is_symlink() or STATE.stat().st_uid!=os.getuid():parser.error('状態ディレクトリが不正です')
    today=datetime.now(JST).date();start,end=bounds(today,args.audit_30)
    if start>end:parser.error('同期対象日はありません')
    with entry_lock(PATHS['locks'],'daily') as assert_lock:
        status={'mode':'apply' if args.apply_manifest else 'dry_run','started_at':datetime.now(JST).isoformat(),'status':'running','from':str(start),'to':str(end)}
        write_state(STATE,'status.json',status);record('start',**status)
        try:
            if args.apply_manifest:
                approval=manifest_path(args.apply_manifest,PATHS)
                manifest=json.loads(approval.read_text(encoding='utf-8'))
                days=sorted(manifest.get('days',{}))
                if not days or days!=sync_range.dates(date.fromisoformat(days[0]),date.fromisoformat(days[-1])) or date.fromisoformat(days[0])<ANCHOR or date.fromisoformat(days[-1])>=today or len(days)>31:
                    raise RuntimeError('反映範囲は基準日以降・前日までの連続31日以内に限ります')
                for day in days:
                    if (STATE/('commit-pending-'+day+'.json')).exists():raise RuntimeError('未解決のコミット保留記録: '+day)
                    obj=sync_range.load_snapshot(manifest['days'][day]['snapshot'],manifest['days'][day]['sha256'],day)
                    if len(obj['tables']['race_master'])==0:raise RuntimeError('本番0行の日は自動確定できません: '+day)
                assert_lock()
                code,stdout,stderr=run_owned(range_command(days,args.apply_manifest,approval.digest),3600,python=CONFIG['executables']['python'])
                assert_lock()
                if code:raise RuntimeError('範囲反映失敗。監査ログと保留記録を確認してください')
                status.update(status='sync_success',finished_at=datetime.now(JST).isoformat(),days=days)
            else:
                days=sync_range.dates(start,end)
                def checked(day,mode):
                    assert_lock()
                    result=sync_range.invoke(day,mode)
                    assert_lock()
                    return result
                results=scan(days,run=checked,report=lambda entry:(record('day_checked',**entry),print(json.dumps(entry,ensure_ascii=False),flush=True)))
                status.update(status='dry_run_pass',finished_at=datetime.now(JST).isoformat(),results=results)
            write_state(STATE,'status.json',status);record(status['status'],mode=status['mode'])
            print(json.dumps({'status':status['status'],'from':str(start),'to':str(end),'status_file':str(STATE/'status.json')},ensure_ascii=False))
            return 0
        except Exception as exc:
            status.update(status='failed',finished_at=datetime.now(JST).isoformat(),error=str(exc))
            write_state(STATE,'status.json',status);record('failed',mode=status['mode'],error_type=type(exc).__name__)
            print('日次処理停止:',str(exc),file=sys.stderr);return 1
if __name__=='__main__':sys.exit(main())
