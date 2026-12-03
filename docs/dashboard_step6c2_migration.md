# STEP 6-C② 段階移植記録

## 判定・実行制限

2026-12-03。ブランチcodex/wsl-dashboard-integration、HEAD/mainは
2f34c323b71175979f34cafb45eb7dbf4551031c。ステージング・commit・pushなし。
本工程の判定は隔離移植と基本テストまでのPASS。実環境での実行可否を意味しない。

移植先はanalysis/dashboard/。未検証の子孫プロセス回収経路を実環境で
起動させないため、Python runtime_guardとPHP dashboardRuntimeGuardが明示的に停止する。
CLIのconfig検査・日付検査の後、最初のファイル生成/外部接続前に停止。
Pythonのinvokeにもガードを設ける。解除用CLI引数や環境変数は設けない。
STEP 6-C③でタイムアウト・commit境界・障害テストを完了し、実行承認を得るまで解除しない。

## 出典と変更の区分

開始前8ファイルのSHA256、バックアップ6ファイル、移植元7ファイルのSHA256/サイズは
dashboard_step6c2_baseline.jsonに保存。移植後のSHA256・行差分数・対応先は
dashboard_step6c2_provenance.jsonに保存する。接続先や認証参照の旧固定値を
パッチ全文としてGitへ転載しない。

| 移植元 analysis/ | 移植先 analysis/dashboard/ | 区分・変更理由 |
|---|---|---|
| dashboard_diff_engine.py | 同名 | バイト一致の単純コピー。正式PHP判定とは一本化しない |
| dashboard_sync_calendar.py | 同名 | バイト一致の単純コピー。日次CLIへ新たに接続しない |
| dashboard_sync_prepare.php | 同名 | 設定分離、import安全化、実行保留。SQL取得・列・主キー・日付・孤児・6艇未満の保持は維持 |
| dashboard_sync.php | 同名 | 設定分離、manifest必須化、snapshot検証関数抽出、実行保留、例外値のログ漏洩抑止 |
| dashboard_sync_range.py | 同名 | 設定引数伝播、保存先分離、日付判定抽出、実行保留。日順/preflight/各日照合は維持 |
| dashboard_daily_sync.py | 同名 | 設定引数伝播、保存先分離、実行保留、状態writerの依存分離 |
| dashboard_daily_probe.py | dashboard_state.py のwrite_stateのみ | 旧CLIは移植しない。状態保存を抽出し、書込名をstatus.jsonに限定 |

PHP正式反映経路のmapRows/buildPlan/readLocal/insertPlannedの4関数は元ソースとバイト一致。
差分計算をPythonへ置換しない。SQLite試験もPostgreSQL試験も今回実施しない。

対象外: 初回単日専用、認証補助、集計器・検証器、Web、systemdドラフト、
output内のコピー/調査スクリプト、実データ/秘密鍵/pgpass。今回の実行環境への配置なし。

## Python・PHPの設定契約

明示した同一外部JSONをPython --config、PHP --configで渡す。秘密値は引数にしない。
新PHPローダーdashboard_settings.phpと既存Pythonローダーは同じ項目・型・制限を検証。
未知項目/欠損/JSON重複キー（エスケープ同値も含む）/0600違反/所有者違反/
相対・symlink・親移動・DSN区切りや制御文字を含むパス/DB名混同/非loopback sourceを拒否。
PHPローダーは純粋に設定を読む。Pythonを子起動して検証を代行しない。
.envや既存本番設定へのfallbackはない。実ユーザー・DB名・権限の確認は接続adapterで別途必要。

Python側の変更はDSNに使うパスの制御文字・空白・セミコロン・バックスラッシュ拒否と
説明更新のみ。同期consumerではconnect<=8秒、SQL<=30秒、lock<=3秒をさらに要求。
設定基盤の集計向け上限(connect30/SQL90/lock10)を同期で利用して安全制限を緩めない。

| 出力 | 新しい場所 |
|---|---|
| snapshot | runtime_root/snapshots/prepare-*/snapshot.json |
| manifest | runtime_root/snapshots/manifests/range-plan-*.json |
| 監査ログ | runtime_root/logs/ |
| 日次・範囲・単日のlock | runtime_root/locks/ |
| status/events/commit-pending/commit-verified | runtime_root/state/ |
| data/output/reports | runtime_root配下（集計/Web接続は次工程） |

runtimeと認証参照はcheckout外。今回外部実設定やruntime領域を作成しない。
配置前には全ディレクトリの所有者・権限・symlinkを利用直前に検証し、
既存pending/verified/成功記録の移行を別途設計する。旧runtimeを自動で読み込まない。

## 安全契約の維持・強化点

- 本番はREAD ONLY / REPEATABLE READ。同一source txで3表取得。専用ロールの実権限は未検証。
- source/analysisは別DB名、分析はUnix socket。接続後のID照合を設定値で維持。
- SSHのBatchMode、ホスト鍵検証、IdentitiesOnly、forward失敗停止を維持。
  known_hostsを明示。agent指定は元の経路を維持し、nullならIdentityAgent=none。
- 任意鍵の保護は変更しない。実鍵の存在/認証/専用SSHユーザー制限は今回検証しない。
- 日付/JST/当日明示dry-run/当日未来apply禁止/31日上限/基準日との関係を維持。
- 単日applyは明示manifestにsnapshotパスとSHAが一致することを追加要求。
  これは技術的な本人承認認証ではない。保存済snapshotの利用で、最新sourceの再取得はしない。
- range applyは全日preflightと各日直前の最新source再取得を維持。
  単日manifest契約と整合するため、再取得照合後の実apply引数には承認済の元snapshotを渡す。
  未同期時の再取得SHAが承認SHAと一致する条件を維持し、承認後変化は停止する。
- changed/destination_onlyで停止、INSERT専用、SERIALIZABLE日次tx、直前差分/hash、
  COMMIT前後全行全列照合、COMMIT保留/不明時停止は元のPHP経路を維持。
- 本人承認の自動化、30日より古い補完、1日1回skip、自動起動は追加しない。

## 基本テストの隔離と結果

既存settingsテスト8件PASS。新しいtests/test_migration.pyは14件PASS。
新テスト内のmatrixで欠損・不正値・PHP/Pythonの受理一致、人工3表差分の一致、
日付/範囲、hash/manifest、pending、provisional、設定引数、後続日停止、
再実行skip、import副作用なし、実行保留を確認した。

PHPは固定のtests/php_fixture_harness.phpのみをphp -n + posixで起動。
PDOは未ロード。ネットワーク・シェル/子プロセス起動関数を起動時からdisable_functionsで禁止。
harnessでPDO不在・禁止関数不在を確認し、条件に反すれば終了する。
Pythonはsocketと同期Popenを先にmockで遮断し、実同期CLIを起動しない。
PHP harness用の固定コマンド起動だけを例外にし、productionが生成したコマンドは実行しない。
人工fixtureはTemporaryDirectoryで作成・削除。新たな認証ファイルや実環境データなし。
全Python/PHPは構文検査。実PG rollbackテストは移植も実行もしない。

## STEP 6-C③の必須課題

1. nested start_new_sessionと子孫プロセス所有関係、TERM→KILL→待機上限、
   PHPパイプの同時読取・上限、prepare終了待ち。旧dailyのTERM後無期限waitを解消。
2. PostgreSQL依存部分はまずfake PDO/接続factoryでtx各境界を検証。
   COMMIT前失敗、COMMIT不明、COMMIT後不一致、ログ失敗、rename/fsync失敗、
   pendingの保全と再起動時停止を検証。実DB試験は別承認の隔離環境のみ。
3. symlink/TOCTOU、runtime各サブディレクトリ・lock/監査ログの所有者・mode、
   設定・manifestの変更/置換、snapshotの列定義許容範囲を敵対的fixtureで検証。
4. source専用SELECT権限、SSH転送先制限、Unix socket先の実IDは静的には保証しない。
5. PHPの厳密比較とPythonの型等価性には元の差がある。人工fixtureの一致だけで
   あらゆるDB型・NULL・数値文字列に対する同等性と判断しない。
6. 実行保留を解除する前にこれらを完了する。自動運用や既存runtimeの置換は別承認。

本工程のGOは隔離されたSTEP 6-C③検証へ進める判定。実同期GOではない。

## 最終検証記録

- 2026-12-03。基本移植テスト14件 + 純粋diff/calendar回帰9件 + 前回settings8件 = 31件PASS。
- Python10ファイルをメモリ上compile、PHP4ファイルをphp -n -lで構文検査し全件PASS。
- git diff --check成功。新規未追跡ファイルを含む秘密鍵/トークン/認証URL/headerパターン0件。
  設定例・人工test値は架空。未知形式の秘密情報を完全検出する保証ではない。
- 前回8ファイルのうちsettings.pyと設定/安全契約/計画の3文書だけ変更。
  settingsはDSNパスの拒否条件と説明、文書は本工程の到達点追記。
  .gitignore、設定例、前回test、前回検証記録は不変。
- 既存150ファイルはバックアップmanifestのSHA256と一致。
  バックアップと既存証跡6ファイルは開始時SHA256と一致。
- 共通4ファイル不変。analysis/outputの追跡88ファイル、モデル等も変更なし。
- main/HEAD不変、専用ブランチ、staging0。commit/pushなし。
- DB/SSH/HTTP接続、実同期CLI起動、cron/サービス変更、runtime適用なし。
- 一時fixture領域なし。PHP fixture子処理はsubprocess.runで回収済み。
  同期/SSH子処理は起動していない。
- STEP 6-C② PASS / STEP 6-C③の隔離検証へGO。
  実行保留ガードは維持し、実DB/実同期の許可とは区別する。
