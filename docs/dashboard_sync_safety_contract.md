# WSLダッシュボード同期安全契約（STEP 6-C①）

## 適用範囲と根拠

2026-12-03の既存WSLコードを静的に確認した移植前の仕様。
既存実行環境は変更しない。新しい設定ローダーは同期コアに未接続であり、
この追加によって既存同期処理の安全性が改善されたとは扱わない。
本書の「実装」は既存コードで確認できる制御、「運用」は人による承認・権限管理、
「未実装」は後工程での課題を指す。今回は接続、同期、実DB試験を行わない。

根拠（すべて既存 analysis/）:
- dashboard_sync_prepare.php: source/localトランザクション、列照合、取得、SSH finally。
- dashboard_sync.php: mapRows/buildPlan/readLocal/insertPlanned、メインapply経路。
- dashboard_sync_range.py: load_snapshot/prepare_approved/process/main。
- dashboard_daily_sync.py: bounds/classify/scan/main。
- dashboard_daily_probe.py: write_stateと旧prototypeの起動済み判定。
- dashboard_diff_engine.py: validate/plan（純粋関数、PHP反映経路とは別実装）。
- dashboard_sync_calendar.py: plan_dates（現行dailyのboundsとは別実装）。
既存test_dashboard_sync_range.py、test_dashboard_daily_sync.pyは模擬依存による
順序・停止・分類の検証。test_dashboard_pg_rollback.phpは実分析DBへ接続するため、
通常のユニットテスト群に含めない。今回はいずれも実行していない。

## 本番読取りと対象データ

実装: prepareは専用読取りロールのユーザー名、DB名、transaction_read_only=onを照合。
REPEATABLE READ READ ONLYの同一sourceトランザクション内で列定義と3テーブルを取得。
親はrace_master.race_date、子はその親race_codeへのJOINで選択し、別のrace_code日付範囲件数と照合。
sourceとdestinationのスナップショットは別DBで独立しており、両DBをまたぐ共通スナップショットではない。
本番へのSQL書込み経路は設けない。SELECT専用権限の維持は運用条件。

| テーブル | 主キー | 取得時に記録・照合する列（順序も比較） |
|---|---|---|
| race_master | race_code | race_code, race_day, race_date, stadium_name, race_number |
| race_result_detail | race_code, lane_number | race_code, rank, lane_number, player_id, player_name, motor_number, boat_number, exhibition_time, entry_course, start_timing, goal_time, technique |
| race_payouts | race_code | race_code, trifecta_combination, trifecta_payout, trio_combination, trio_payout, exacta_combination, exacta_payout, quinella_combination, quinella_payout |

列名一覧は保存済みsnapshotから静的に確認したもの。実行時はinformation_schemaの
列名・型・udt_nameをsource/destinationで比較する。PK制約そのものの実DB再調査は今回行わない。
NULLや値を補完しない。6艇未満（0行を含む）の詳細を除外しない。
主キー欠損・重複、13文字race_codeと日付先頭8文字の不一致、race_date不一致、
親なし子行は停止。日付範囲外の孤児・マスター削除・日付移動を全履歴から完全検出する仕組みではない。
疑わしい行を削除候補として自動採用してはならない。

## SSH・認証とタイムアウト

実装: prepareは固定agent socket所有者、pgpass 0600と所有者を確認。
SSHはBatchMode、ConnectTimeout=8、StrictHostKeyChecking=yes、IdentitiesOnly=yes、
ExitOnForwardFailure=yes。ローカルloopbackのみで待受し、既使用ポートでは停止。
SSHは自分のproc_openハンドルだけをfinallyで終了する。既存トンネルを乗っ取らない。
DB接続8秒、取得SQL30秒、source並列ワーカー抑止。秘密鍵・pgpassをスナップショットへ含めない。
運用: 専用SSHアカウントの転送先制限とSELECT専用DB権限を維持。
未実装: prepareのプロセス終了待ち・PHPパイプ読み取りの上限、子孫の確実な回収。
日次の3600秒timeout後にはTERM後の無制限communicateがあり、KILL期限がない。
rangeの120秒→TERM→5秒→KILLはあるが、各段のstart_new_sessionによって
上位から下位の全子孫を一括回収できるとは限らない。移植時の安全必須課題。

## 日付・承認・反映条件

実装: JSTの当日・未来日のapply禁止。当日の取得は明示include-today dry-runのみで、
provisional snapshotはapply拒否。範囲は連続31日以内。
daily通常範囲はmax(2026-11-28, JST今日-30日)から前日。
audit-30は直近30日を読取り再照合。daily applyは基準日以降・前日まで・連続31日以内。
単日とrangeのCLIにはdailyと同じ基準日下限はない。全経路が同じ期間制約とは表現しない。

実装: range applyにはdashboard-sync-range/v1 manifestと正確な日付集合が必要。
snapshotはprepare-*直下のsnapshot.json、日付、非暫定、SHA256を照合。
全日preflightを実施後、各日反映直前に再取得し、承認snapshotのtables/columnsと比較。
未同期なら再取得snapshot全体のSHA256も承認値と一致する必要がある。
完全一致済みならINSERTを省略できる。snapshotには分析DBの取得時点も入るため、
source不変でもdestination変更で全体ハッシュは変化し得る。

運用: manifest指定はユーザー本人の認証済み承認ではない。署名や承認主体の認証は未実装。
手動レビューと明示承認を別に必要とする。単日applyはsnapshotとhashのみで
rangeの再取得preflightを実行しないため、運用同等とは扱わない。

## 分析DBのINSERT専用契約

実装: changedまたはdestination_onlyが1件でもあれば停止。UPDATE/DELETE/TRUNCATEは行わない。
applyはUnix socket、実DB名、inet_server_addr=NULLを照合。
日単位SERIALIZABLE READ WRITE、SQL30秒、lock_timeout=3秒。
反映直前に現DB差分とsnapshot差分を比較し、ファイルSHA256を再検証。
insertPlannedが3表を同一トランザクションでINSERTし、COMMIT前に全行全列の一致を照合。
検証・INSERT失敗ではROLLBACK。日付範囲全体は単一トランザクションではなく、
先に確定した日は後続日失敗でも取り消さない。失敗した日以降は停止。

COMMIT前にcommit-pending記録を排他的作成しflush/fsync。
COMMIT試行後の例外はcommit_result_unknown、COMMIT成功後の例外はpostcommit_failure。
COMMIT後は別のREAD ONLYトランザクションで全行全列照合し、成功ログを記録してから
pendingをcommit-verifiedへrename。COMMIT後の問題をROLLBACK済みと扱ってはならない。
未解決pendingがあるapplyは停止。自動再試行禁止。DB実状態の再照合と人の調査が先。
ログ書込み・rename失敗でもpendingが残り得る。成功ログだけで確定判断しない。
ディレクトリfsyncやCOMMIT境界のクラッシュ耐性は追加検証課題。

## 排他・状態・再実行

実装: daily-state/daily.lock、dashboard-sync-range.lock、dashboard-sync.lockをflock非待機取得。
単日ロックが各DB反映を直列化するが、階層間の全処理を一つのロックで包むものではない。
再実行は現状態比較、同一行は追加しない。競合は停止。dry_run_passはsync_successと別状態。
元データ0件はdailyでempty_unconfirmed。永久確定扱いにしない。
日次は同日成功によるskipをしないため、同日複数回再照合する。
旧probeは失敗を含むattempt_dateで当日再実行を抑制するため日次確定台帳として使用しない。
日次は旧probeのwrite_stateだけをimportする。状態はファイルに永続化。
30日より古い未同期日の自動補完、真正な承認、自動承認は本契約に含めない。

## STEP 6-C②追記：移植版との差

本文は既存実行環境の契約を示す。新しいanalysis/dashboard/では、
単日applyにも明示manifestによるsnapshotパス/SHA指定一致を要求する。
最新source再取得は範囲applyの契約として維持し、単日と同一視しない。
範囲反映は再取得照合の後、承認済みsnapshot参照を単日へ渡す。
設定は外部JSON、保存先はruntime配下に分離。旧probeのCLIは移植せずwriterのみ抽出。
Python/PHP実行保留ガードにより、未検証の子プロセス/commit経路は実環境で起動不可。
解除はSTEP 6-C③での検証と承認後。元コードの計算/SQL/commit契約は維持するが、
本工程の人工fixture検証だけでPostgreSQLの実動作を保証しない。
