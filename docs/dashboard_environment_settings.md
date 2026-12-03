# ダッシュボード環境設定の分離基盤

## 採用方式・適用範囲

analysis/dashboard_settings.py + config/dashboard_settings.example.json。
明示した外部JSONのみ読む。環境変数や既存.envへのfallbackはない。
設定ファイルはチェックアウト外、所有者本人、0600、64KiB以内、通常ファイル。
未知項目、重複JSONキー、欠損、不正値は値を含まない共通エラーで停止。
読込でDB/SSH/HTTP接続、子プロセス、ファイル生成を行わない。
実認証情報は格納せず既存pgpass/identity/known_hostsの参照だけを持つ。
テンプレートのDB・ユーザー・ホストは架空。実環境用ファイルは今回作成しない。

runtime_rootはcheckout外かつ親子関係のない絶対パスとし、
data/output/reports/snapshots/locks/logs/stateを導出する。ディレクトリは作らない。
パスの相対指定、親移動、現在位置指定、既存symlink経由を拒否。
認証ファイル・agent参照はcheckout/runtime外。分析接続はUnix socketディレクトリのみ。
sourceはloopback tunnel、remoteはloopback PostgreSQLのみ。接続時の実DB名・実ユーザー・
read_only・サーバーの正当性の再確認は将来のconsumerで必須。
検査時から実使用までのTOCTOU、親ディレクトリのアクセス制御、認証ファイル権限、
実行ファイルの存在・信頼性はこのローダー単独で保証しない。

## 設定一覧（旧実装の参照と新設定）

実際の接続先IP、ホーム、認証内容はテンプレートに移さない。
必須設定の欠損時は全体を安全停止。agent_socketのみnullを許容するが、
これは鍵認証が成功することを保証せず、自動的に保護なし鍵を選ぶ機能でもない。

| 項目 | 現在の参照元・利用者 | 必須/環境依存/秘密 | 推奨分離 |
|---|---|---|---|
| 実行root | sync.php ROOT定数、prepare/daily/rangeの__DIR__/__file__、build/validate project-root | 必須/環境依存/非秘密 | コードrootは配置基準、runtime_rootは外部JSON |
| data/output/reports | prepare output/sync-trial、sync監査、build output/trial-*、validateとWebのdata | 必須/環境依存/データは非公開 | runtime_paths、後工程でconsumerへ注入 |
| snapshot/manifest | prepare-*、range load_snapshot | 必須/環境依存/実データ含む | runtime snapshots、SHA/場所制限維持 |
| lock/log/state/pending | sync/range/daily内定数、probe write_state | 必須/環境依存/監査データ | runtime locks/logs/state、既存状態移行は別承認 |
| 分析DB | prepare/sync/buildのPDO、validate source.database | 必須/環境依存/接続識別子 | analysis.database、接続後current_database照合維持 |
| Unix socket/port/user | 固定PDO、buildのDBユーザー指定 | 必須/環境依存/参照のみ | analysis.socket_dir/port/user、TCP fallback禁止 |
| 本番DB/user | prepareのPDOとsource照合 | 必須/環境依存/参照のみ | source.database/user、専用SELECTロールをconsumerで検証 |
| 本番SSH | prepare cmd配列 | 必須/環境依存/非秘密 | ssh.host/user、BatchMode等は設定で緩和しない |
| SSH identity/known_hosts | prepareのidentity、SSH既定known_hosts | 必須/環境依存/パス参照 | ssh.identity_file/known_hosts_file、内容コピー禁止 |
| agent socket | prepare/unlock固定、SSH_AUTH_SOCK上書き | 任意nullable/環境依存/認証能力の参照 | ssh.agent_socket、従来鍵経路を維持 |
| pgpass | prepareホーム固定、PDO/libpq依存 | 必須/環境依存/内容は秘密 | source.pgpass_fileのみ。consumerで所有者0600再確認 |
| tunnel port | prepare 15432、接続先loopback | 必須/環境依存/非秘密 | source.port、listen先は127.0.0.1固定 |
| timeout | prepare 8/30、sync SQL30/lock3、range120、daily3600、build90 | 必須/環境依存/非秘密 | timeouts、現行上限を緩めない。daily全体は後工程で別管理 |
| timezone | daily/range/日付検証JST、監査UTCも混在 | 必須/非秘密 | Asia/Tokyo固定。監査UTC表記は別途保持可 |
| Python/PHP/SSH | subprocessのPATH検索、systemdドラフト絶対パス | 必須/環境依存/非秘密 | executablesの絶対パス、実使用前に検証 |

新設定ではconnect 1..30秒、statement 1..90秒、lock 1..10秒、child 1..120秒、
lock<=statement<child、connect<childを要求。実際の同期consumerでは現在の30秒SQL等を
用途別にさらに制限する必要がある。このローダーは集計にも備えた上限である。

## 共通ファイルとGit除外

.env.example/common/db_connect.php/common/db_env.php/config/place_map.phpは
WSLとGitHub版でバイト一致を確認。複製も編集もしない。
既存getPDOは本番共通機能用として維持し、新同期の接続入口として暗黙利用しない。

追加ignoreは /var/dashboard/ と /config/dashboard_settings.local.json のみ。
既存/var/除外を明示化するコメントであり、既存analysis/output、追跡済み88ファイル、
モデル/joblibを削除・追跡解除しない。実設定は原則checkout外であり、
ローカル設定ignoreは誤登録防止。仕様書、settings.example、テストfixtureは除外しない。

## STEP 6-C②追記

移植先analysis/dashboard/のPython/PHPは同一外部JSON契約を明示利用する。
PHPはdashboard_settings.phpで独立検証し、Python子プロセスへ委譲しない。
DSN用パスの制御文字・空白・セミコロン・バックスラッシュも両言語で拒否。
同期consumerはconnect<=8/statement<=30/lock<=3を追加要求する。
manifestはruntime snapshots/manifests、pendingはstate、ログ/lockも分離。
旧実行環境は未変更。未検証プロセス経路は実行保留ガードで止めている。
設定基盤の接続だけで実運用安全性が検証済みとは扱わない。
詳細はdashboard_step6c2_migration.mdを参照。
