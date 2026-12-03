#!/usr/bin/env python3
"""Sequential per-day sync; --apply requires a reviewed dry-run manifest."""
import argparse
import fcntl
import hashlib
import json
import hashlib
import os
import re
import signal
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parent
from dashboard_runtime import configure, runtime_guard, manifest_path, assert_clear, assert_live_profile
from dashboard_settings import _path
from dashboard_files import secure_read, PinnedFile, entry_lock, atomic_json
from dashboard_process import run_owned
OUT = None
PATHS = None
CONFIG = None
CONFIG_PATH = None
CONFIG_DIGEST = None
APPROVAL_DIGEST = None

def configure_runtime(path):
    global OUT, PATHS, CONFIG, CONFIG_PATH, CONFIG_DIGEST
    pin=PinnedFile(path,private=True)
    CONFIG, PATHS, CONFIG_PATH = configure(path,expected_digest=pin.digest)
    pin.read_bytes()
    CONFIG_DIGEST=pin.digest
    OUT = PATHS['snapshots']

def validate_range(start, end, today, apply=False, include_today=False):
    if start>end or (end-start).days>30 or end>today or (end==today and (apply or not include_today)):
        raise ValueError('Invalid range or date mode')

def single_command(day, mode, snapshot=None, sha=None, manifest=None, include_today=False):
    if mode not in ('dry-run','apply'):
        raise ValueError('Invalid mode')
    if hashlib.sha256(secure_read(CONFIG_PATH,private=True)).hexdigest()!=CONFIG_DIGEST:
        raise RuntimeError("Configuration generation changed")
    command=[CONFIG['executables']['php'],str(ROOT/'dashboard_sync.php'),'--config',CONFIG_PATH,'--config-sha256',CONFIG_DIGEST,'--date',day,'--'+mode]
    if include_today:command.append('--include-today')
    if mode=='apply':
        if not snapshot or not sha or not manifest:raise ValueError('Explicit approval reference required')
        command += ['--manifest-sha256',APPROVAL_DIGEST or hashlib.sha256(secure_read(manifest,private=True)).hexdigest(),'--snapshot',snapshot,'--sha256',sha,'--manifest',manifest]
    return command


def dates(start,end):
    return [(start+timedelta(days=i)).isoformat() for i in range((end-start).days+1)]

def load_snapshot(path, expected_hash, day):
    path=_path(str(path)).resolve(strict=True)
    if path.name!='snapshot.json' or path.parent.parent != OUT.resolve() or not path.parent.name.startswith('prepare-'):
        raise RuntimeError('スナップショットの場所が不正です')
    raw=secure_read(path,private=True)
    if hashlib.sha256(raw).hexdigest()!=expected_hash:
        raise RuntimeError('承認対象のスナップショットハッシュ不一致')
    obj=json.loads(raw)
    if obj.get('date')!=day or obj.get('provisional',False):
        raise RuntimeError('対象日不一致または暫定スナップショットです')
    return obj

def invoke(day, mode, snapshot=None, sha=None, include_today=False, manifest=None):
    runtime_guard()
    assert_live_profile(CONFIG)
    command=single_command(day,mode,snapshot,sha,manifest,include_today)
    code,stdout,stderr=run_owned(command,CONFIG['timeouts']['child_seconds'],python=CONFIG['executables']['python'])
    try: result=json.loads(stdout)
    except json.JSONDecodeError: result=None
    if code or not isinstance(result,dict):
        detail=json.dumps(result,ensure_ascii=False) if result is not None else stderr.strip()
        raise RuntimeError('単日処理失敗: '+detail)
    expected='sync_success' if mode=='apply' else 'dry_run_pass'
    if result.get('date')!=day or result.get('status')!=expected:
        raise RuntimeError('単日処理の結果が不正です')
    return result

def prepare_approved(day,approved,run=invoke):
    assert_clear(PATHS)
    if (PATHS['state']/('commit-pending-'+day+'.json')).exists():
        raise RuntimeError('前回コミット結果が未確認のため停止: '+day)
    old=load_snapshot(approved['snapshot'],approved['sha256'],day)
    fresh=run(day,'dry-run')
    new=load_snapshot(fresh['snapshot'],fresh['sha256'],day)
    if old.get('tables')!=new.get('tables') or old.get('columns')!=new.get('columns'):
        raise RuntimeError('承認後に本番データまたは列定義が変化しました')
    already=all(not item['insert'] and not item['changed'] and not item['destination_only'] for item in fresh['counts'].values())
    if not already and fresh['sha256']!=approved['sha256']:
        raise RuntimeError('承認後に分析DBの差分が変化しました')
    return fresh,already

def range_log(event,day,**kwargs):
    path=PATHS['logs']/'dashboard-sync-range.jsonl'
    record={'time':datetime.now(ZoneInfo('UTC')).isoformat(),'event':event,'date':day,**kwargs}
    with path.open('a',encoding='utf-8') as stream:
        os.chmod(path,0o600)
        stream.write(json.dumps(record,ensure_ascii=False)+'\n')
        stream.flush()
        os.fsync(stream.fileno())

def process(days,mode,manifest=None,run=invoke,log=range_log):
    # Complete preflight before any write. Each day is checked again just before its commit.
    if mode=='apply':
        for day in days:
            try:
                prepare_approved(day,manifest['days'][day],run)
                log('preflight_pass',day)
            except Exception:
                log('preflight_failed',day)
                raise
    results=[]
    for day in days:
        try:
            if mode=='dry-run':
                result=run(day,'dry-run')
            else:
                fresh,already=prepare_approved(day,manifest['days'][day],run)
                if already:
                    result={'date':day,'status':'already_synced','counts':fresh['counts']}
                else:
                    result=run(day,'apply',manifest['days'][day]['snapshot'],manifest['days'][day]['sha256'])
            log(result['status'],day,counts=result.get('counts',{}))
            results.append(result)
        except Exception:
            log('failed_or_unknown' if mode=='apply' else 'dry_run_failed',day)
            raise
        print(json.dumps(results[-1],ensure_ascii=False),flush=True)
    return results

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--config',required=True)
    p.add_argument('--config-sha256')
    p.add_argument('--from','--from-date',dest='start',required=True)
    p.add_argument('--to','--to-date',dest='end',required=True)
    modes=p.add_mutually_exclusive_group();modes.add_argument('--dry-run',action='store_true');modes.add_argument('--apply',action='store_true')
    p.add_argument('--include-today',action='store_true')
    p.add_argument('--expected-1129-sha256')
    p.add_argument('--manifest-sha256')
    p.add_argument('--manifest',help='--applyで使用する承認済みドライランのマニフェスト')
    global APPROVAL_DIGEST
    a=p.parse_args()
    try: start=date.fromisoformat(a.start);end=date.fromisoformat(a.end)
    except ValueError: p.error('日付はYYYY-MM-DDで指定してください')
    today=datetime.now(ZoneInfo('Asia/Tokyo')).date()
    try:validate_range(start,end,today,a.apply,a.include_today)
    except ValueError:p.error('範囲は31日以内、未来日不可。当日は明示したdry-runのみです')
    if a.apply and (not a.manifest or a.include_today):p.error('--applyにはマニフェストが必要です')
    try:
        configure_runtime(a.config)
        if a.config_sha256 and a.config_sha256!=CONFIG_DIGEST:raise ValueError("Configuration generation changed")
        assert_clear(PATHS)
        runtime_guard()
    except (ValueError, OSError, RuntimeError) as exc:
        print(str(exc),file=sys.stderr);return 1
    if not OUT.is_dir() or OUT.is_symlink():p.error('出力ディレクトリが不正です')
    os.umask(0o077)
    lock_path=PATHS['locks']/'dashboard-sync-range.lock'
    with entry_lock(PATHS['locks'],'range') as assert_lock:
        workdays=dates(start,end)
        try:
            if a.apply:
                approval=manifest_path(a.manifest,PATHS)
                manifest=json.loads(approval.read_text(encoding='utf-8'))
                APPROVAL_DIGEST=approval.digest
                if a.manifest_sha256 and a.manifest_sha256!=APPROVAL_DIGEST:raise ValueError("Manifest generation changed")
                if manifest.get('format')!='dashboard-sync-range/v1' or set(manifest.get('days',{}))!=set(workdays):raise RuntimeError('マニフェストの日付範囲が不一致')
                for day in workdays:
                    item=manifest['days'][day]
                    if not re.fullmatch('[a-f0-9]{64}',item.get('sha256','')):raise RuntimeError('マニフェストのハッシュが不正')
                def apply_checked(day,mode,*args):
                    assert_lock()
                    result=invoke(day,mode,*args,manifest=a.manifest)
                    assert_lock()
                    return result
                results=process(workdays,'apply',manifest,run=apply_checked)
            else:
                def run(day,mode,*args):
                    assert_lock()
                    result=invoke(day,mode,*args,include_today=(day==today.isoformat()))
                    assert_lock()
                    if day=='2026-11-29' and a.expected_1129_sha256 and result['sha256']!=a.expected_1129_sha256:raise RuntimeError('11月29日の期待ハッシュ不一致')
                    return result
                results=process(workdays,'dry-run',run=run)
                if a.expected_1129_sha256:
                    selected=[x for x in results if x['date']=='2026-11-29']
                    if not selected or selected[0]['sha256']!=a.expected_1129_sha256:raise RuntimeError('11月29日の期待ハッシュ不一致')
                manifest={'format':'dashboard-sync-range/v1','days':{x['date']:{'snapshot':x['snapshot'],'sha256':x['sha256']} for x in results}}
                name=PATHS['manifests']/('range-plan-'+datetime.now(ZoneInfo('UTC')).strftime('%Y%m%dT%H%M%S')+'-'+os.urandom(4).hex()+'.json')
                atomic_json(PATHS['manifests'],name.name,manifest)
                print(json.dumps({'status':'dry_run_completed','manifest':str(name),'provisional':end==today},ensure_ascii=False),flush=True)
        except (RuntimeError,ValueError,OSError,KeyError,json.JSONDecodeError) as exc:
            print(json.dumps({'status':'stopped','error':str(exc)},ensure_ascii=False),file=sys.stderr,flush=True)
            return 1
    return 0
if __name__=='__main__':sys.exit(main())
