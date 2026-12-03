# STEP 6-C③ 隔離回帰・障害注入検証

## 結論

2026-12-03 / WSL2 Ubuntu-24.04 / miyazaki。
STEP 6-C③ FAIL、STEP 6-C④ NO-GO。
実行保留ガードは維持。製品ソースや安全契約は変更していない。
安全保証にプロセス監督、ファイルの同一性、永続的な反映状態管理をまたぐ
設計変更が必要と判断し、依頼14節の停止条件に従って修正を拡大しない。
失敗テストはskip/expectedFailure化せず残す。今回のFAILは実データ破損の発生を意味しない。
本番・実分析DB・SSH・HTTPには接続していない。

## 出発点・証跡

開始23ファイルのSHA256とバックアップ6ファイルを
dashboard_step6c3_baseline.jsonに記録。
全66テストのID・PASS/FAIL・エラー型をdashboard_step6c3_results.jsonへ保存。
本書は実装の障害再現と未検証の区別を記録する。実DBの内容や認証情報は含まない。
途中のprobes、同一テストの再実行、matrix内部条件は合計件数へ加算していない。

## 隔離方法

- 元の31件は前回の人工fixture・PHP harnessによる検証をそのまま実行。
- 新規PHP fault harnessはphp -n + posixのみ。実PDO拡張不在を検査し、
  ネットワーク/SSH/シェル・子処理起動関数を起動前にdisable_functionsで禁止。
  PDOという名前のメモリ内テストadapterだけを定義し、DBドライバは使わない。
- 実PHP sourceのINSERT〜COMMIT〜catch/finally断片をそのまま取り出して実行。
  設定・snapshot・監査ログ・pending・lockはすべて専用TemporaryDirectory内。
  adapterが返す列と行は人工3行だけ。ガードのあるCLI本体は起動せず、ガードも変更しない。
  これは製品のトランザクション制御断片の検証であり、PostgreSQL統合試験ではない。
- プロセス試験は固定されたPython人工fixtureだけを起動。
  製品rangeの通信/timeout/result断片にそのPopenを注入する。
  observerはsubreaperとなり、試験でforkした子孫をPIDfdで識別・回収・waitする。
  製品回収に漏れがあった場合もobserverが回収する。PID名での広範囲killは禁止。
- Python新障害試験はaudit hookでsocket作成を禁止（Unix socketも対象）。
  親中断試験のkillpgはmockで遮断し、実PIDを使わない。
- SQLiteは既存の:memory:模擬試験1件のみ。PostgreSQLの保証と数えない。
- ディスク満杯/権限不足は例外注入または一時領域の権限で模擬。
  実ファイルシステムは満杯にしていない。人工fixture以外は変更しない。

## 集計（重複なし）

| 群 | PASS | FAIL | ERROR | 判定 |
|---|---:|---:|---:|---|
| 前回設定8件 | 8 | 0 | 0 | PASS |
| 前回移植14件 | 14 | 0 | 0 | PASS |
| 前回純粋diff/calendar9件 | 9 | 0 | 0 | PASS |
| 新トランザクション障害15件 | 13 | 2 | 0 | FAIL |
| 新プロセス断片6件 | 4 | 2 | 0 | FAIL |
| 新ファイル・lock・状態13件 | 4 | 9 | 0 | FAIL |
| 既存SQLiteメモリ内模擬1件 | 1 | 0 | 0 | PASS（模擬のみ） |
| 合計 | 53 | 13 | 0 | FAIL |

## 既存テストとの対応

| 既存テスト | 今回の扱い |
|---|---|
| test_dashboard_diff_engine.py | C②移植済み9件を再実行。重複コピーなし |
| test_dashboard_sync.php | 元7項目を調査。初回/再実行/遅延/変更/削除候補/日付/孤児は既存fixture群で対応。スクリプトの重複移植なし |
| test_dashboard_sync_range.py | 旧3項目を調査。全日preflight、途中停止、already_syncedはC②の3項目で対応 |
| test_dashboard_daily_sync.py | bounds/classify/後続停止はC②fixtureで対応。旧mainの認証失敗記録を含む完全回帰はNOT_TESTED（ガードを解除しない） |
| test_dashboard_transaction_sim.py | test_transaction_simulation.pyへバイト一致コピーし、SQLiteメモリ内1件PASS |
| test_dashboard_pg_rollback.php | 読取り調査のみ。実分析DBへ接続する原本はコピー・実行しない |

この対応表は旧CLI全体の回帰が完了したという主張ではない。

## 障害試験の観測

### トランザクション

PASS: BEGIN失敗、preflight不一致、INSERT途中エラー、コミット前不一致/切断はCOMMITしない。
COMMIT時の断線について、adapter上で「未反映」「反映済み応答消失」の両方を試験。
どちらもcommit_result_unknown、pending保持、非正常終了となった。
COMMIT後不一致・再接続不能・ログ不能もpendingを保持し正常終了しない。
pending作成失敗はCOMMIT前にROLLBACKし、COMMITを試みない。
上記は実DBの挙動や永続化を証明するものではない。

FAIL:
- rollback_fail: catch内のrollBackが再度throwし、状態分類・監査・pending作成へ進まない。
  adapterの既存状態はこの例では未反映だが、実DBについて未反映と推測してはならない。
- verified_rename_fail: COMMIT後、verifiedへのrename失敗を注入。
  pendingとpostcommit_failureは残るが、その前にsync_successイベントも記録される。
  後続の完了判定が成功イベントだけを信用できない。

### プロセス

PASS: 正常終了、異常終了、通常timeout、SIGTERM無視→SIGKILL。
FAIL: 別sessionの孫は製品rangeのkillpgから残る。observerが回収した。
KeyboardInterruptは製品通信ブロックの終了処理を通らず、mock子処理の回収がない。
実daily/PHP/SSH全段の親SIGTERM/SIGKILLや実パイプ競合はNOT_TESTED。
旧dailyのTERM後無期限communicate、PHPの逐次pipe読取/無期限proc_closeも静的に残る。

### ファイル・排他・状態

PASS: 同一inodeの二重flock拒否、残存lockファイルでも非保持なら取得可能、
日次/範囲/単日の別名lockを保持できること、破損pendingでも再試行停止、
破損snapshotを採用しないこと。
後者2つとlockの2メソッドで計4件。これは全CLI間の排他回帰完了ではない。

FAIL:
- configをstat直後に差替えると、検証時0600でない別inodeを読み得る。
- 親の設定確定後にファイル内容を変更すると、子へパスだけを渡すため同一設定を保証できない。
- 検証後manifestの差替えは検証済みバイト列へ固定されない。
- snapshot親directoryを検査直後にsymlinkへ置換できる。
  試験は同じSHAのバイト列を使っており、ハッシュ不一致データを通したという意味ではない。
  内容ハッシュの保護とパス・格納元の保護を区別する。
- lock pathを別inodeへ置換すると別lockを取得できる（通常flockの性質）。
  これは試験fixtureでの競合再現であり、運用でlockを削除する手順ではない。
- 状態保存のENOSPC/EACCES/replace失敗/途中中断では元statusは維持されるが、
  .status.json.PIDが残り、同じPIDの再試行を妨げ得る（4件）。

## 必要な改修案（今回は未実装）

| 発見事項 | 根本原因 | 対象 | 提案する改修と契約への影響 |
|---|---|---|---|
| detached孫/中断の回収漏れ | 各段で別session、所有範囲を共有しない | daily/range/prepare/単日の子起動 | 一つの監督プロセス、PIDfd・subreaper等による所有管理、TERM/KILL/回収の全段上限。timeout延長で代替しない |
| rollback失敗で分類不能 | エラー処理内の例外未保護 | sync.php transaction catch | 元エラー/rollback結果/COMMIT有無を別記録。未知結果を永続停止。同期契約を緩めない |
| 成功と失敗イベントの併存 | auditとrenameの確定境界が異なる | sync.php、状態writer | 準備/COMMIT試行/照合/確定を明確な永続state machineへ。単純なrename順変更では監査失敗時にpendingを失うため不可 |
| pending作成不能時の永続停止 | 独立した事前barrierがない | sync/state管理 | 最初のDB変更前に永続attempt barrierを確立。確立不能ならDB変更禁止。正常確定/検証済rollback時だけ厳密に遷移 |
| 検査後ファイル置換 | path-based statとreadが別 | Python/PHP loader、snapshot、manifest | 同じFDでnofollow/openat/fstat/読取、dirfd固定、親子へ設定/manifestの期待hashを伝播。実処理が同じバイト列を使う契約 |
| lock inode置換 | pathnameを排他主体と誤認 | daily/range/sync lock管理 | 保護された管理領域・ディレクトリ固定・inode検証と全段lock ownership。各利用箇所をまとめて設計 |
| state一時ファイル残留 | 失敗時finallyなし、PID名固定 | dashboard_state.py | 一意名、同じ管理dirfdで安全cleanup、fsyncとrename、途中記録の復旧規則 |

プロセス、状態管理、複数言語の設定/manifestをまたぐため、
依頼14節に従い大規模な設計変更を勝手に実装しない。
製品修正前の再現テストは残す。修正後結果は未実装のためNOT_TESTED。
設計確認後に段階修正→同一assertionを再実行し、別の安全契約へすり替えない。

## 未検証・停止範囲

- PHP側のTOCTOU障害注入（通常設定のPython/PHP受理一致は既存試験PASS）。
- 全段の親中断/SIGKILL、PHP stdout/stderr大量出力、準備処理timeoutとSSH終了待ち。
- 全CLIを通る階層lock、実親子呼出しの故障/復旧、lock保持中の実親停止。
- manifest/snapshotの保存失敗・部分書込み・再起動復旧の全経路。
- pendingも監査も書けない状態、電源断、directory fsync境界の永続停止保証。
- PostgreSQLの真のisolation/rollback/commit/接続断、実SSH権限、本番SELECT専用権限。
これらはPASSに含めない。ガードを外さずにテスト可能なadapter境界を設計する必要がある。

## 隔離PostgreSQL試験案（実行しない）

別承認で、専用の使い捨てDB・非本番の専用roleと明示allowlistを用意する。
実分析DBと異なる名前/接続先を必須にし、環境変数/.envのfallbackを禁止。
人工3テーブル・人工データのみを用い、3表原子性、障害、結果照合を検証する。
cleanup対象はそのfixture所有DB/スキーマだけとし、実分析DBの旧rollbackテストは流用起動しない。
通信断COMMITは反映有無の両方を照合し、不明結果の自動再実行を禁止する。
今回はこの環境作成・DB接続・パッケージ導入を行わない。
