# STEP 7-B / 7-C preparation: racer-term provenance and isolated comparison

## Correction and current scope

The Ubuntu-side investigation supplied by the user corrects the STEP7-B assessment:
December2026 officially uses2604. Missing2610 is a next-period acquisition defect, not a missing
December official input. The existing `analysis/racer_term_policy.py` already implements the
correct rule and is reused unchanged. Previous immutable audit reports are preserved; their
2610-as-December-official interpretation is superseded by this document and the new audit addendum.

| Race date months | Official applicability | Existing research replay |
| --- | --- | --- |
| January-April | previous YY10 | previous YY10 |
| May-June | previous YY10 | current YY04 |
| July-October | current YY04 | current YY04 |
| November-December | current YY04 | current YY10 |

User-supplied source finding: fan2610.lzh was published on2026-11-23 and applies2027-01-01 through
2027-06-30. Publication date is not an effective date. The exact publication time and examination
period must come from verified originals/Ubuntu evidence; they are not invented from file code.
The contract explicitly supports race years2001-2099, matching its2000-based YY interpretation.
Other centuries stop rather than guessing.

This change is an offline preparation/validation foundation. It does not implement live acquisition,
DB apply, automatic execution, full prediction migration, model retraining or production activation.
No existing official-term activation/shadow/Strict Forward/forecast route is changed or called.
Other STEP7-B blockers (today entries, local runtime, external HTTP, as-of/exhibition isolation,
missing supplemental history and verified deadline input) remain separate from this correction.

## Three explicit selection paths

`official-effective` uses `term_for_race_date`: Jan-Jun previous October, Jul-Dec current April.
It requires the applicable dataset to have been published and observed by as_of. It never falls
back to the latest file or to a different term. Missing2610 does not block December2604 comparison.

`latest-published` is catalog-only: choose the newest effective period among datasets already
published and observed. Re-uploading an old period later does not make it the latest performance
period. Same-period revisions are ambiguous and require review. A published next-period file is
reported separately and cannot authorize current-race inference.

`legacy-replay` mirrors the existing Jan-Apr/May-Oct/Nov-Dec research mapping. It is intentionally
separate and is checked against the unchanged pure legacy helper across an entire year. It must
not silently substitute2604 for a missing2610 or be relabelled as official applicability.

## Provenance manifest

`boatrace-racer-term-provenance/v1` records these independently:

- term_info and format;
- publication.date, timezone-aware publication.at or null, and hash-bound source evidence;
- examination.from/to and its own source evidence (never inferred from race month/file name);
- effective.from/to, official policy version and source evidence;
- acquisition.fetched_at and original archive name, bytes and SHA256;
- exact column schema (name/type/nullability), schema SHA256, sorted full-row SHA256 and row count.

Evidence and archive references are single basenames under an explicit local asset root. Symlinks,
path escapes, hash/size mismatches, duplicate JSON/PK keys, missing columns, NULL violations and
non-lossless values are rejected. Numeric database decimals must be lossless strings, not JSON
floating-point numbers. Every supplied column participates in the row hash; fixtures intentionally
use a small artificial schema rather than claiming all144 real columns have been transferred.
The comparison bundle is capped at16MiB, each opaque archive64MiB, each dataset20000 rows.

A date-only publication record cannot prove intraday availability on that day. It is usable after
that date, subject also to fetched_at<=as_of; an exact verified instant supports intraday ordering.
Data published after cutoff or acquired later is unavailable. as_of has a timezone and must match
the target race day in JST. Archived historical replay requires original availability evidence;
fetching an old file now cannot prove it was present in an earlier local snapshot.

1970-01-01 calculation fields are retained unchanged in raw racer rows, but are rejected as
examination provenance. No raw dates are repaired, replaced or used to derive the real examination
period. Existing2604 rows do not by themselves establish publication/examination provenance.

The verifier proves local file/hash/metadata consistency, not publisher authenticity. It deliberately
reports `source_authenticity=NOT_ATTESTED_BY_HASH_ALONE`. Ubuntu original recovery/publication proof
and trusted provenance acceptance remain prerequisites. No synthetic acquisition-success notice,
7-A policy or real-data acceptance manifest is created.

## Model compatibility and execution hold

Existing models may have been trained under the research mapping. The current helpers and model
files are not changed. `model_alignment` binds declared training policy, model SHA256, feature schema
SHA256 and training source commit to a hashed evidence JSON file. Missing/UNKNOWN training provenance
is unverified; different training/inference policies are a mismatch. A matching declaration is
reported only as `DECLARED_POLICY_MATCH`, not empirical model compatibility or production approval.
Even this result always has prediction_execution_allowed=false and formal_prediction_eligible=false.

Actual model training lineage, feature parity, serialized runtime compatibility, unchanged historical
replay and statistical comparisons must be accepted separately. No joblib/pickle is deserialized,
no model is trained, and no predictor or formal store is invoked by this package. Applying the new
calendar to all existing models is explicitly prohibited. The old-version reproduction and a future
official-version candidate need distinct versioned model/input/feature identities.

## Offline CLI and validation

From the reviewed source root, the only product entry is:

```text
python3 -B -m analysis.prerace.inspect_terms --bundle <offline-comparison.json> --asset-root <private-assets>
```

It reads an explicit `boatrace-term-comparison/v1` bundle with purpose=offline-comparison. There are
no DB connection options, apply options, scheduler hooks or model execution options. Output contains
selected terms/counts/full-row hashes and hold reasons, never source rows or arbitrary exception text.
Failure to validate the bundle exits2. A valid comparison may contain a HELD replay/catalog path;
that is not a sync success receipt or permission to execute a prediction.

Unit tests cover January1/July1, all leap-year official ranges, all365 legacy days, publication and
observation cutoffs, date-only precision, metadata/hash/schema/NULL/PK/path tampering, raw1970 retention,
next-term separation and model lineage mismatch. Only the new suite is required; unchanged207-case
and14-case dashboard groups are not repeated.

The explicit PostgreSQL harness:

```text
python3 -B analysis/prerace/validation/term_pg_isolated.py --run-isolated --source-commit <reviewed-checkpoint> --evidence-dir <new-private-directory>
```

It verifies committed source bytes before initdb, exports only this package and the existing official
calendar to a new `/tmp/boatrace-prerace-term-*` root, and creates `prerace_term_fixture` in a new
PostgreSQL17 cluster. listen_addresses is empty; the socket and port25487 are private and explicit.
It never connects to devdb/boatrace_analysis or SSH. SQL fixture writes occur only in that disposable
instance. Product selection uses actual rows read through REPEATABLE READ READ ONLY and real CLI.
Identity is checked before stopping/removing only its own cluster. A cleanup uncertainty retains
its directory for investigation. The six fake players, examination/publication evidence (except the
user-supplied2610 calendar facts), archives and model bytes are ARTIFICIAL. LZH parsing and actual
model inference are NOT_TESTED; opaque bytes are not genuine archives/models.

## Next integration gates

Ubuntu audit must settle actual retrieval paths, restored source archive hashes and evidence,
publication/examination/effective periods, existing forecast term selection and training lineage.
The original STEP7-B report's 2610 shortage must not be reused as a December official-data stop.
The previous1643 local2604 rows are an observed data inventory, not a newly verified complete model
input. Current-day input/as-of safety, official/legacy parity and environment provisioning still
require their own fixtures and approval. STEP7-A's historical3-table INSERT-only contract, today's
apply ban, pending/lock protections and real notification requirement remain unchanged.

A new release slot contains preparation code and manifests only: no database settings, credentials,
input acceptance, production model copy, automatic activation or current-pointer switch. Existing
release/runtime and all earlier evidence remain preserved. This is the bounded term/provenance
portion of STEP7-C, not a claim that the full current-day sync/prediction engine is complete.
