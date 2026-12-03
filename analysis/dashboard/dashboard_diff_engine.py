#!/usr/bin/env python3
"""Pure, read-only planning primitives. Deliberately has no DB apply operation."""
import hashlib
import json
from datetime import date

TABLES = ('race_master', 'race_result_detail', 'race_payouts')
KEYS = {'race_master': ('race_code',), 'race_result_detail': ('race_code', 'lane_number'), 'race_payouts': ('race_code',)}

def digest(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()

def validate(day, tables):
    parsed = date.fromisoformat(day)
    prefix = parsed.strftime('%Y%m%d')
    if set(tables) != set(TABLES):
        raise ValueError('対象テーブルが不完全です')
    indexes = {}
    for table in TABLES:
        index = {}
        for row in tables[table]:
            if not isinstance(row, dict) or any(row.get(k) is None for k in KEYS[table]):
                raise ValueError('主キー欠損')
            code = row['race_code']
            if not isinstance(code, str) or len(code) != 13 or not code.startswith(prefix):
                raise ValueError('対象外または不正なrace_code')
            key = tuple(str(row[k]) for k in KEYS[table])
            if key in index:
                raise ValueError('主キー重複')
            if table == 'race_master' and row.get('race_date') != day:
                raise ValueError('race_dateとrace_codeの日付不一致')
            index[key] = row
        indexes[table] = index
    parents = {k[0] for k in indexes['race_master']}
    for table in TABLES[1:]:
        if any(k[0] not in parents for k in indexes[table]):
            raise ValueError('マスターのない子行')
    return indexes

def plan(day, source, destination):
    src, dst = validate(day, source), validate(day, destination)
    result = {}
    for table in TABLES:
        a, b = src[table], dst[table]
        added = sorted(a.keys() - b.keys())
        absent = sorted(b.keys() - a.keys())
        changed = sorted(key for key in a.keys() & b.keys() if a[key] != b[key])
        result[table] = {'insert': added, 'changed': changed, 'destination_only': absent, 'same': len(a.keys() & b.keys()) - len(changed)}
    conflicts = any(result[t]['changed'] or result[t]['destination_only'] for t in TABLES)
    return {'date': day, 'tables': result, 'requires_review': conflicts, 'source_sha256': digest(source)}
