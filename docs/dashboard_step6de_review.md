# STEP 6-D・E 最終レビュー（コミット前）

## 対象とレビュー結果
開始branch codex/wsl-dashboard-integration、HEAD/main 2f34c323b71175979f34cafb45eb7dbf4551031c。
STEP 6-C最終manifestの66ファイルを相対パス・SHA256で全照合した。削除0、既存変更4、追加62。
今回追加する本レビュー・試験証跡・将来計画3ファイルを含め69ファイルを明示stageする。
移植元/先/hash/理由は既存acceptance manifestとprovenanceに保持し、既存証跡は上書きしない。

- 設定：外部private config、未知項目/秘密項目拒否、Python/PHPの契約、世代hash伝播、接続プロフィール照合。dotenv fallbackなし。
- 同期：同一source READ ONLY snapshot、主キー/全列比較、changed/destination_only停止、INSERT限定、JST当日/未来禁止、31日以内、日次は基準日と30日境界維持。
- transaction：DB接続前のdurable attempt、COMMIT前後照合、unknown/rollback失敗/監査失敗の保留、receipt照合、不明結果の再実行禁止。
- 排他/記録：private runtime、directory inode registry、FD安定読取り、atomic renameとfsync、隠れた不完全記録の検知。
- 子孫：Linux subreaper/PIDfd、所有子孫のみTERM/KILL、両pipe排出、親死亡制御pipe、lock FD継承と回収後解放。
- 集計：既存品質条件/SQL結合/率/Wilsonは保持、KRYと24場の出力契約、CSV/JSON/SHA検証。人工query adapter試験であり実SQL/PG型の保証ではない。
- Web：24場/6タブ、基本・コースの事前計算表示、欠損安全表示、reference_valueと場品質の区別、XSS防止、既存responsive CSS維持。
- 運用：認証helperは明示TTY用ソースのみ、systemdは未登録.inドラフト。実行保留ガードは無条件例外のまま有効。
- 既存Ubuntu予想・正式成果物・共通4件・追跡output88件を変更しない。実環境への配置なし。

## 最終試験
既存66 + 安全性15 + 集計10 + Web7 + 運用3 = 101/101 PASS。
前回受入証跡の101個のtest IDと完全一致。所要11.65秒。
Python23、PHP15、JavaScript2の構文PASS。全変更ファイルの末尾空白/NULLなし。tracked差分のgit diff --checkはPASS。新規ファイルまでstageした検査ではdashboard_sync_prepare.php:92のEOF空行1件を検出した。既存受入manifestとのバイト一致を優先し、その書式警告のみ既知事項として保持する。
関連既存テストの追加候補を調査したが、対象Web/設定の独立した旧テストは存在しない。
関連回帰は101件内の設定8・Web7・集計10で実施。Strict Forward等の無関係なテストは実行しない。
テストは一時fixture/fake PDO/人工process/人工DOMで隔離、実DB/SSH/実Webは実行しない。

## 機密情報と保全
66対象の秘密鍵形式、既知token形式、認証URL/header、直接password等をローカル検査。
候補1件は設定拒否検査用の人工値（analysis/test_dashboard_settings.py:60）、実秘密0件。
実snapshot・実manifest・実ログ/lock/pending・archive・生成JSON/CSV・cacheは含まれない。
docsのJSONは静的検証証跡で実DB行を含まない。既存.gitignoreの挙動を維持し、人工fixture/sourceは非除外。
既存runtime150件とbackup6件は元manifest/hashと一致。共通4件・output88件は変更なし。
人工テストの一時領域/子孫プロセス残存なし。詳細は今回のreview_results JSON。

## GitHub統合条件
GitHub mainは開始期待SHAと一致。branch保護/ruleset/必須checkはなし（チェックPASSという意味ではない）。
GitHub設定画面でworkflow未作成、webhook0、environment0、Pages無効、installed appはChatGPT Codex Connectorのみを確認した。
GitHubに確認可能な自動本番配置の設定は認めない。リポジトリ外のサーバーpolling/独自cron等は本番接続禁止のため未調査。
GitHub app APIの一部管理endpointは非対応/権限不足のため既存認証済みブラウザーで読み取り確認した。設定変更なし。
hook/filterの独自定義なし。merge commit、検証済みhead固定、main不変確認を必須とする。
push/PR/merge結果・最終commit/treeは完了報告に記録する。本書は統合前レビューの証跡。

## NOT_TESTED・制約
実PostgreSQL/SQL計画/実DB型、実SSH/HBA/SELECT権限、実Web/実端末pixel、実運用負荷、物理停電は未検証。
同一UID/管理者の全runtime改ざん、OS/監督process SIGKILL、ストレージ全消失には通常cleanupで完全保証しない。
DB・認証・サービス・旧runtimeへ変更なし。STEP 6-Fは別承認の隔離実DB試験へ進めるが、配置/ガード解除/自動同期は未承認。
