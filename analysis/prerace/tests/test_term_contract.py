import ast
from copy import deepcopy
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from analysis.prerace import term_contract as t
from analysis.prerace.tests.fixture_support import bundle, dataset, model


class FixtureCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="prerace-term-unit-")
        self.root = Path(self.tmp.name)
    def tearDown(self):
        self.tmp.cleanup()
    def compare(self, value):
        return t.compare_bundle(value, self.root)
    def bad(self, value, code):
        with self.assertRaisesRegex(t.TermError, "^" + code + "$"):
            self.compare(value)


class CalendarContract(unittest.TestCase):
    def test_january_first_and_previous_december(self):
        self.assertEqual(t.term_for_race_date(date(2027, 1, 1)), "2610")
        self.assertEqual(t.term_for_race_date(date(2026, 12, 31)), "2604")
    def test_july_first_and_previous_june(self):
        self.assertEqual(t.term_for_race_date(date(2026, 6, 30)), "2510")
        self.assertEqual(t.term_for_race_date(date(2026, 7, 1)), "2604")
    def test_december_official_is2604(self):
        self.assertEqual(t.term_for_race_date(date(2026, 12, 4)), "2604")
    def test_entire_year_matches_effective_range(self):
        for n in range(366):
            d = date(2028, 1, 1) + timedelta(days=n)
            lo, hi = t.effective_range(t.term_for_race_date(d))
            self.assertLessEqual(lo, d); self.assertGreaterEqual(hi, d)
    def test_legacy_mirror_matches_existing_pure_helper(self):
        p = Path(__file__).resolve().parents[2] / "analyze_tamagawa_boaters_hypothesis.py"
        node = next(n for n in ast.parse(p.read_text()).body if isinstance(n, ast.FunctionDef) and n.name == "term_info_for_date")
        self.assertFalse(any(isinstance(n, ast.Call) for n in ast.walk(node)))
        scope = {"date": date};exec(compile(ast.Module(body=[node], type_ignores=[]), str(p), "exec"), scope)
        for n in range(365):
            d = date(2026, 1, 1) + timedelta(days=n)
            self.assertEqual(t.legacy_term_for_date(d), scope["term_info_for_date"](d))
    def test_different_legacy_boundaries_are_not_rewritten(self):
        self.assertEqual(t.legacy_term_for_date(date(2026, 5, 1)), "2604")
        self.assertEqual(t.term_for_race_date(date(2026, 5, 1)), "2510")
        self.assertEqual(t.legacy_term_for_date(date(2026, 11, 1)), "2610")
        self.assertEqual(t.term_for_race_date(date(2026, 11, 1)), "2604")
    def test_unsupported_century_and_datetime(self):
        for d in (date(2000, 1, 1), date(2100, 1, 1), datetime(2026, 12, 4)):
            with self.assertRaises(t.TermError):t.target_day(d)


class AvailabilityAndProvenance(FixtureCase):
    def test_december_ready_with_only2604(self):
        out = self.compare(bundle(self.root))
        self.assertTrue(out["paths"]["official-effective"]["data_complete"])
        self.assertEqual(out["paths"]["official-effective"]["selected_term"], "2604")
        self.assertEqual(out["paths"]["legacy-replay"]["reason"], "LEGACY_REPLAY_TERM_MISSING")
        self.assertFalse(out["prediction_execution_allowed"])
    def test_latest2610_not_the_current_official_term(self):
        out = self.compare(bundle(self.root, ("2604", "2610")))
        self.assertEqual(out["paths"]["official-effective"]["selected_term"], "2604")
        self.assertEqual(out["paths"]["latest-published"]["selected_term"], "2610")
        self.assertFalse(out["paths"]["latest-published"]["effective_for_target"])
        self.assertNotEqual(out["paths"]["official-effective"]["selected_rows_sha256"], out["paths"]["legacy-replay"]["selected_rows_sha256"])
    def test_before_publication_rejected_without_fallback(self):
        b = bundle(self.root, ("2610",), "2026-11-22");out=self.compare(b)
        self.assertEqual(out["paths"]["legacy-replay"]["reason"], "NOT_PUBLISHED")
        self.assertEqual(out["paths"]["official-effective"]["reason"], "OFFICIAL_TERM_MISSING")
    def test_date_only_publication_same_day_is_unproven(self):
        b=bundle(self.root,("2610",),"2026-11-23")
        self.assertEqual(self.compare(b)["paths"]["legacy-replay"]["reason"],"PUBLICATION_TIME_UNPROVEN")
    def test_exact_publication_instant_boundary(self):
        b=bundle(self.root,("2610",),"2026-11-23");m=b['datasets'][0]['manifest']
        m['publication']['at']='2026-11-23T08:00:00+09:00';m['acquisition']['fetched_at']='2026-11-23T08:00:00+09:00'
        self.assertEqual(self.compare(b)['paths']['legacy-replay']['status'],'COMPARED')
        b['as_of']='2026-11-23T07:59:59+09:00'
        self.assertEqual(self.compare(b)['paths']['legacy-replay']['reason'],'NOT_PUBLISHED')
    def test_acquired_after_asof_unavailable(self):
        b=bundle(self.root);b['datasets'][0]['manifest']['acquisition']['fetched_at']='2026-12-04T10:00:00+09:00'
        self.assertEqual(self.compare(b)['paths']['official-effective']['reason'],'NOT_OBSERVED_AT_ASOF')
    def test_january_first_accepts2610_and_july_first2704(self):
        for target,term in [('2027-01-01','2610'),('2027-07-01','2704')]:
            out=self.compare(bundle(self.root,(term,),target))
            self.assertEqual(out['paths']['official-effective']['selected_term'],term)
    def test_utc_and_jst_agree(self):
        b=bundle(self.root);b['as_of']='2026-12-04T00:00:00+00:00'
        self.assertEqual(self.compare(b)['paths']['official-effective']['selected_term'],'2604')
    def test_naive_asof_and_wrong_day(self):
        b=bundle(self.root);b['as_of']='2026-12-04T09:00:00';self.bad(b,'TIMEZONE_REQUIRED')
        b['as_of']='2026-12-03T09:00:00+09:00'
        self.assertEqual(self.compare(b)['paths']['official-effective']['reason'],'ASOF_TARGET_DAY_MISMATCH')
    def test_1970_cannot_be_manifest_examination(self):
        b=bundle(self.root);b['datasets'][0]['manifest']['examination']['from']='1970-01-01'
        self.bad(b,'LEGACY_SENTINEL_NOT_PROVENANCE')
    def test_1970_raw_columns_preserved_and_not_provenance(self):
        b=bundle(self.root);before=deepcopy(b);self.compare(b);self.assertEqual(b,before)
        self.assertEqual(b['datasets'][0]['rows'][0]['calc_period_from'],'1970-01-01')
    def test_archive_mutation_and_size(self):
        b=bundle(self.root);(self.root/'fan2604.lzh').write_bytes(b'CHANGED');self.bad(b,'ASSET_HASH_MISMATCH')
        b=bundle(self.root);b['datasets'][0]['manifest']['acquisition']['archive']['bytes']+=1;self.bad(b,'ARCHIVE_SIZE_MISMATCH')
    def test_evidence_hash_and_schema_hash(self):
        b=bundle(self.root);(self.root/'proof-2604.txt').write_bytes(b'CHANGED');self.bad(b,'ASSET_HASH_MISMATCH')
        b=bundle(self.root);b['datasets'][0]['manifest']['schema_sha256']='0'*64;self.bad(b,'SCHEMA_HASH_OR_KEY_MISMATCH')
    def test_effective_period_conflict_and_examination_order(self):
        b=bundle(self.root);b['datasets'][0]['manifest']['effective']['from']='2026-05-01';self.bad(b,'EFFECTIVE_RANGE_POLICY_MISMATCH')
        b=bundle(self.root);b['datasets'][0]['manifest']['examination']['to']='2027-01-01';self.bad(b,'INVALID_EXAMINATION_RANGE')
    def test_duplicate_row_missing_column_null_and_decimal(self):
        for transform,code in [(lambda d:d['rows'].append(deepcopy(d['rows'][0])),'DUPLICATE_PRIMARY_KEY'),(lambda d:d['rows'][0].pop('average_start'),'INVALID_FIELDS'),(lambda d:d['rows'][0].update(player_id=None),'NULL_CONSTRAINT_MISMATCH'),(lambda d:d['rows'][0].update(average_start=0.165),'LOSSLESS_SCALAR_REQUIRED')]:
            b=bundle(self.root);d=b['datasets'][0];transform(d);d['manifest']['row_count']=len(d['rows']);d['manifest']['rows_sha256']=t.digest(d['rows']);self.bad(b,code)
    def test_rows_hash_order_and_term(self):
        b=bundle(self.root);b['datasets'][0]['rows'][0]['average_start']='0.999';self.bad(b,'ROW_ORDER_OR_HASH_MISMATCH')
        b=bundle(self.root);b['datasets'][0]['rows'].reverse();self.bad(b,'ROW_ORDER_OR_HASH_MISMATCH')
        b=bundle(self.root);b['datasets'][0]['rows'][0]['term_info']='2610';self.bad(b,'ROW_TERM_OR_KEY_MISMATCH')
    def test_asset_path_and_symlink_rejected(self):
        b=bundle(self.root);b['datasets'][0]['manifest']['publication']['evidence']['path']='../escape';self.bad(b,'ASSET_PATH_ESCAPE')
        b=bundle(self.root);p=self.root/'proof-2604.txt';p.unlink();p.symlink_to(self.root/'fan2604.lzh')
        with self.assertRaises(OSError):self.compare(b)
    def test_duplicate_term_revisions_do_not_choose_arbitrarily(self):
        b=bundle(self.root);b['datasets'].append(deepcopy(b['datasets'][0]));out=self.compare(b)
        self.assertEqual(out['paths']['official-effective']['reason'],'DUPLICATE_TERM_REVISION_REQUIRES_REVIEW')
        self.assertEqual(out['paths']['latest-published']['reason'],'AMBIGUOUS_LATEST_PUBLICATION')
    def test_latest_period_not_old_republication(self):
        b=bundle(self.root,('2604','2610'));m=b['datasets'][0]['manifest'];m['publication']['date']='2026-12-01';m['acquisition']['fetched_at']='2026-12-02T09:00:00+09:00'
        self.assertEqual(self.compare(b)['paths']['latest-published']['selected_term'],'2610')
    def test_missing_required_player_is_not_complete(self):
        b=bundle(self.root);b['required_player_ids'].append('missing-fixture-player')
        out=self.compare(b)['paths']['official-effective'];self.assertFalse(out['data_complete']);self.assertEqual(out['missing_player_count'],1)
    def test_declared_old_training_does_not_accept_new_policy(self):
        b=bundle(self.root,('2604','2610'));b['model']=model(self.root);out=self.compare(b)
        self.assertEqual(out['paths']['official-effective']['model_alignment'],'TRAINING_INFERENCE_POLICY_MISMATCH')
        self.assertEqual(out['paths']['legacy-replay']['model_alignment'],'DECLARED_POLICY_MATCH')
        self.assertFalse(out['prediction_execution_allowed'])
    def test_unknown_training_remains_unverified(self):
        b=bundle(self.root);b['model']=model(self.root,'UNKNOWN')
        self.assertEqual(self.compare(b)['paths']['official-effective']['model_alignment'],'TRAINING_POLICY_UNVERIFIED')
    def test_official_training_match_still_does_not_authorize_prediction(self):
        b=bundle(self.root);b['model']=model(self.root,t.POLICY_VERSION);out=self.compare(b)
        self.assertEqual(out['paths']['official-effective']['model_alignment'],'DECLARED_POLICY_MATCH')
        self.assertFalse(out['formal_prediction_eligible'])
    def test_model_bytes_change_is_detected(self):
        b=bundle(self.root);b['model']=model(self.root);(self.root/'fixture-model.txt').write_bytes(b'changed')
        self.assertEqual(self.compare(b)['paths']['official-effective']['reason'],'ASSET_HASH_MISMATCH')
    def test_training_evidence_cannot_be_rebound_to_other_model(self):
        b=bundle(self.root);b['model']=model(self.root);p=self.root/'fixture-training-evidence.json'
        d=json.loads(p.read_text());d['model_sha256']='0'*64;p.write_text(json.dumps(d))
        import hashlib
        b['model']['training_evidence']['sha256']=hashlib.sha256(p.read_bytes()).hexdigest()
        self.assertEqual(self.compare(b)['paths']['official-effective']['reason'],'TRAINING_EVIDENCE_BINDING_MISMATCH')
    def test_publication_date_time_and_acquisition_conflicts(self):
        b=bundle(self.root);b['datasets'][0]['manifest']['publication']['at']='2026-06-16T09:00:00+09:00'
        self.bad(b,'PUBLICATION_DATE_TIME_CONFLICT')
        b=bundle(self.root);b['datasets'][0]['manifest']['acquisition']['fetched_at']='2026-06-14T09:00:00+09:00'
        self.bad(b,'ACQUIRED_BEFORE_PUBLICATION')
    def test_latest_catalog_does_not_hide_missing_official(self):
        out=self.compare(bundle(self.root,('2610',)))
        self.assertEqual(out['paths']['official-effective']['reason'],'OFFICIAL_TERM_MISSING')
        self.assertEqual(out['paths']['latest-published']['selected_term'],'2610')
        self.assertFalse(out['paths']['latest-published']['prediction_execution_allowed'])
    def test_parser_rejects_duplicate_keys_float_nonfinite_and_symlink(self):
        p=self.root/'input.json'
        for raw in ['{"a":1,"a":2}','{"a":0.123}','{"a":NaN}']:
            p.write_text(raw)
            with self.assertRaises(t.TermError):t.read_json(p)
        p.unlink();p.symlink_to(self.root/'other')
        with self.assertRaises(OSError):t.read_json(p)
    def test_cli_comparison_and_default_deny(self):
        b=bundle(self.root);p=self.root/'input.json';p.write_text(json.dumps(b));root=Path(__file__).resolve().parents[3]
        q=subprocess.run([sys.executable,'-B','-m','analysis.prerace.inspect_terms','--bundle',str(p),'--asset-root',str(self.root)],cwd=root,capture_output=True,text=True,timeout=5)
        self.assertEqual(q.returncode,0);self.assertFalse(json.loads(q.stdout)['prediction_execution_allowed'])
        q=subprocess.run([sys.executable,'-B','-m','analysis.prerace.inspect_terms'],cwd=root,capture_output=True,text=True,timeout=5);self.assertEqual(q.returncode,2)


if __name__ == '__main__':unittest.main()
