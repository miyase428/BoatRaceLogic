# STEP 6-C③安全性改修・④～⑦ 最終受入

## 工程判定

| 工程 | 判定 | 根拠 |
|---|---|---|
| ③ | PASS（隔離範囲） | 元66件すべて維持・PASS、追加安全性15件PASS |
| ④ | PASS（人工query adapter） | 集計/検証10件、KRY/24場144コース、Wilson/CSV/JSON/SHA |
| ⑤ | PASS（人工描画/DOM） | Web7件、24場/6タブ/コース/指標/欠損/XSS/NULL |
| ⑥ | PASS（ソース・ドラフト） | 運用3件、旧依存整理、明示TTY認証補助、未登録unit |
| ⑦ | PASS（隔離範囲） | 合計101件PASS、構文/差分/機密情報/保全確認 |

元66 + 15 + 10 + 7 + 3 = 101（再実行やmatrix内部を二重加算しない）。
最新試験証跡はdashboard_integration_acceptance_tests.json。
それ以前のFAIL記録や中間結果は履歴として保存し、上書きしない。
現在のソースSHA・出典・追加変更一覧はdashboard_integration_acceptance_manifest.json。

## 設計・変更一覧

詳細はdashboard_safety_revision_design.md。
- A: dashboard_transaction.php / dashboard_io.php。DB接続前のdurable attempt、
  COMMIT不明とROLLBACK失敗の分類、receiptによる最終監査、保留の自動解除禁止。
- B: process_supervisor.py / dashboard_process.py / dashboard_process.php。
  subreaper/PIDfd/所有系統、両pipe、制御pipe、継承lock FD、bounded cleanup。
- C: dashboard_files.py / dashboard_state.py。atomic temp/rename/fsync/cleanup、
  中断後の不完全記録検知。
- D: Python/PHP settings、range/daily/single。FD読取り・世代digest、
  private directoryと永続inode registryを用いた階層排他。
- actual I/O経路はconfig値とは別にboatrace_analysis/devdb/専用SELECT roleの
  許可プロフィールを確認し、fixture設定を実接続へ流用しない。
  DSNは設定から構築し、接続後のcurrent_database等も照合。fallbackなし。
- 集計/検証はanalysis/dashboard/。元SQL/率/Wilsonを保持。
- web/venue_data.phpと専用dataset境界、既存CSS追記、JSのデータ操作。
- 認証helperは未実行。旧pgpass作成helperは移植保留。systemdは*.inのみ。

## 保証・未検証

通常のLinuxローカルFSと0700/0600保護、協調する実行ユーザーの条件で検証。
同一UID/管理者が全runtimeとregistryを任意改ざんできる場合、OS/監督プロセスへの
SIGKILL、継続するストレージ故障/全消失には通常cleanupだけで完全保証しない。
障害後はDB/attempt/receiptを照合し、保留を人が判断する。

NOT_TESTED: 実PostgreSQL/SQL計画/実DB型/物理停電、実SSH/HBA/SELECT権限、
実Webサーバー/端末のpixel表示、実運用負荷。
これらをPASSへ含めない。実行保留ガードは解除しない。

## 次工程

D/Eのコードレビュー・承認されたcommit/PR統合へGO（今回実施なし）。
推奨順は安全基盤/同期/集計/Web/運用文書。秘密情報・runtimeをstageしない。
Fは別承認の使い捨てDB/roleによる実PG試験、認証・権限・Web表示の検証、
承認版の独立release配置、旧版保持とrollback手順。
DBを自動DELETEして戻さない。旧runtimeを上書きしない。
guard解除、サービス/Windows task有効化、実同期/配置は今回の承認外。
