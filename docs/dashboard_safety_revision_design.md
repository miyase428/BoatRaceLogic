# STEP 6-C 安全性改修・③～⑦ 完了設計

## 判定と範囲

③安全性改修、④集計/検証、⑤Web、⑥旧処理/認証補助/ドラフト、
⑦最終回帰は隔離検証の範囲でPASS。
最終101件、元66件のID欠落なし、元FAIL13件すべてPASS。
詳細IDはdashboard_integration_final_results.json、出典は
dashboard_integration_revision_provenance.json、保全はdashboard_integration_final_preservation.json。

この結果は実PostgreSQL、実SSH、本番権限、配信Webや本番負荷の検証ではない。
実行保留ガードは解除していない。commit/stage/push/PR/mergeなし。
原本ダッシュボード・バックアップ・既存証跡は変更しない。

## 脅威・保証モデル

- Linuxのローカルファイルシステムが通常のatomic rename/fsyncを正しく実装すること。
- runtime/configは本人所有・private mode、他ユーザーから書込み不能なLinux領域。
- 同一UIDの任意コード実行、管理者によるruntime全体と登録情報の同時改ざん、
  カーネル停止、ディスク/ファイルシステム全体の消失・継続的破損は保証外。
- シンボリックリンク、検証と使用の間の置換/変更、誤った接続設定、
  子孫のsetsid、通常の中断・一時的な保存エラーを試験する。
- 保護領域/FD/PIDfd/世代digestを組み合わせる。パスの事前検査だけを保証としない。
- 最終記録の隔離そのものを永続化できないストレージ障害では、運用再開を禁止し、
  オペレーターがDBと記録を確認する。物理的な永続化の保証をテスト結果から推測しない。
- parent SIGTERM/SIGINT、timeoutは試験済み。supervisor自体へのSIGKILL、OS停止、
  管理外UID/管理者の意図的離脱は通常cleanupだけで保証できない。将来のcgroupを併用する。

## A. DB変更前の永続開始記録

dashboard_transaction.phpは実単日apply経路から呼ぶ制御関数。
接続factory、BEGIN、preflight、INSERT、前後照合、監査をadapter化。
テスト専用の別トランザクション実装へ置き換えず、同じ関数に人工PDOを注入する。

1. 全入口が未確定attempt、破損receipt、旧pending、不完全tempを検査。
2. state/attempt-日付.jsonへdate/attempt_id/SHAをatomic保存、ファイルと親dirをfsync。
   ここで失敗すれば接続factory/DB反映へ進まない。
3. 元のSERIALIZABLE、INSERT専用、直前差分/hash、COMMIT前全行全列照合を維持。
4. ROLLBACK例外は二重catchで分類を継続。COMMIT試行前ならrollback_result_unknown、
   試行後ならcommit_result_unknown、成功後ならpostcommit_failure。
5. COMMIT後のREAD ONLY全件照合、必要な監査を完了してからreceiptを永続化。
6. receipt自体が最終状態と権威あるsync_success監査を兼ねる。
   appendログだけは成功根拠にしない。成功receipt後に必須の書込みを残さない。
7. receipt確定失敗は隔離し、開始記録を残す。後続日は停止。
   破損/欠損/矛盾/未完了記録の自動解除・自動再試行はしない。

正常receiptを持つ既存日付も新たなDB差分を照合する。
同じ日付の次の承認済み試行は新しいattempt_idになる。
古いreceiptは監査履歴として残す。既存runtime記録の自動移行は行わない。

## B. 子処理を所有する監督プロセス

process_supervisor.pyは専用subreaperとなり、起動した子と採用した子孫だけを管理する。
/procのPPID系統・開始時刻とPIDfdで識別。名前でkillしない。
PIDが再利用されても開始時刻ごとに別のPIDfdを保持する。
正常/異常/timeout/中断のいずれでも、TERM→短い猶予→KILL→waitの上限付き回収。
孫が別sessionになっても所有系統とsubreaperで回収する。

Python run_owned、PHP DashboardOwnedProcessに全同期子起動を集約。
PHPのstdout/stderrは同時にdrainし、監督側も出力上限16MiBで保持する。
SSHはforeground -Nのまま。ホスト鍵検証/BatchMode/指定先転送を維持。
親と監督のcontrol pipeが閉じた場合も回収する。
ロックFDを監督へ継承し、親の死後も回収完了までカーネルの排他を維持する。
通常の戻りは回収後だけ。終了不能は成功扱いにせず停止する。

人工fixtureによるsetsid、TERM無視/KILL、親TERM/INT、両パイプ各1MiB、
回収前lock取得不能を確認。実SSHやサービスは起動していない。

## C. 永続状態・監査の確定

Python dashboard_files.atomic_json、PHP dashboardAtomicBytes/Jsonが共通責務。
一意temp、0600、flush/fsync、atomic rename、dir fsync。
通常例外/KeyboardInterrupt時に自分の未公開tempを回収。
公開後の確定エラーは不完全記録として隔離する。
強制停止等の残存tempは次回の未完了判定になり、正常成功へ昇格しない。
開始記録が先にあるため、エラー記録をさらに書けなくても元のattemptが停止根拠となる。

PHP版とPython版は異なる実装だが同じ外部JSON契約/親子digestを用いる。
永続化不能が継続する装置そのものの耐障害性や停電試験はNOT_TESTED。
ストレージの復旧と記録照合なしに運用を再開しない。

## D. 同一性・排他

Pythonはnofollow/openatでディレクトリを固定し、同じFDでread/fstat、
読取前後と現在パスのdev/ino/mode/size/mtime_ns/ctime_nsを比較する。
PHPは同一streamで読み、fstat/lstat/親dirの同一性を前後確認し、
一度検証したバイト列を使用する。親子には期待SHAを渡して一致を要求する。
PHPの秒精度メタデータだけに内容の正当性を依存させない。
snapshotは期待SHA、manifest/configは親世代SHAで内容を固定する。
.envや既存本番設定へのfallbackはない。

日次/範囲/単日のlockは別ディレクトリinodeをflockし、正規の階層呼出しを妨げない。
private locks/.lock-identities.jsonにdev/inoを永続登録。
lock対象ディレクトリ自体を置換しても新inodeを再登録せず停止する。
このregistryはPython/PHPで共有。残存lockの存在だけでは稼働中と判断しない。
処理中はパス同一性を再確認。lockを削除して排他回避する手順は設けない。
同一UIDがregistryと全管理ディレクトリを同時に改ざんできる場合は保証外。

## 元FAIL13件の対応とテスト変更理由

| 元IDの末尾 | 改修 |
|---|---|
| config_change_between_parent_and_child | 同一設定世代のSHA伝播。変更時は子起動前停止 |
| config_replaced_after_stat | 同一FDの読取り/属性照合 |
| lock_path_replacement | 実lockディレクトリ置換を永続inode registryで拒否 |
| manifest_replaced_after_path_validation | PinnedFileで世代変更拒否 |
| snapshot_parent_replaced_after_check | nofollow/dirfd固定・再照合 |
| state_write_full | tempのfinally cleanup |
| state_write_interrupt | 同上 |
| state_write_permissions | 同上 |
| state_write_replace | 同上 |
| detached_grandchild_reaped_by_product | 専用subreaper/PIDfdの製品APIを直接試験 |
| keyboard_interrupt_cleanup | 製品run_ownedの例外経路で回収 |
| rollback_fail | catchの保護、事前attemptによる永続停止 |
| verified_rename_fail | receipt確定後のみ成功。未確定は開始記録を保持 |

試験IDは全て維持した。旧実装断片のevalやPath.read_textへの注入は、
リファクタ後の実制御API/FD読取りへ移した。置換・中断・停止という期待は維持。
lockはダミーメタデータではなく実際のlockディレクトリを置換して拒否を検証する。
副作用なしテストはread-only FD openを許容し、書込みフラグを禁止し続ける。
人工fixtureは製品と同じ0600/0700。skip/expectedFailure化や実接続による検査はない。

## ④ 集計・検証

analysis/dashboard/build_venue_actual_course_stats.phpとvalidate_venue_actual_course_stats.php。
SQLのJOIN方式・条件・Wilson/率計算・Phase2A JSON/CSVキーを維持。
品質<70%とコース100件未満のreferenceを混同しない。
analysis設定のUnix socket/実DB名、READ ONLYを接続後照合。
出力は外部runtime/outputの独立run。CLIには実行保留ガード。
元コードの「本番DB」というコメントを実際の分析DBへ修正した。
人工query adapterのKRY/24場144コース、ゼロ/NULL/不正件数/欠損/SHAを検証。
SQL実行計画/真のPG型やJOIN結果はNOT_TESTED。

## ⑤ Web

WSLの実データ表示PHPとGitHub CSS/JSを統合。24場、6タブ、コース/指標切替を維持。
BOATRACE_DASHBOARD_CONFIGは外部設定パスだけ。未設定時はデータ未接続表示。
runtime/data/venue_dashboard/venue_actual_course_stats_v1.jsonを明示読取り。
trial JSONを正式画面と混同しない。schema/件数/率/CI境界を検証し、欠損は未接続。
NULLを0%へ変換しない。HTMLエスケープ、JSON_HEX、JS textContentを使用。
GitHub CSSの既存ルールを保持して実データ用スタイルを追加。
人工PHP描画とNode VMのDOM模擬で検証。Webサーバー/実ブラウザーは起動しない。
スマホmedia queryは維持。実ブラウザーのpixel/端末レイアウト検証はNOT_TESTED。

## ⑥ 旧処理・認証・systemd

- 旧probe CLIは移植せず、state writerのみ新実装へ分離。
- calendar/diffは互換維持。Python/PHP判定を無理に一本化しない。
- dashboard_sync_20261128.phpは旧環境に残し、汎用版の実データ検証後に別承認で退役。
- 旧setup_dashboard_auth.pyは固定パス/agent起動/pgpass作成を持つため移植保留。
  認証初期設定を同期経路へ取り込まない。
- 新unlock_dashboard_agent.pyは明示--unlockとTTYを要求し、設定・所有者・権限・socketを確認。
  agent新規起動/鍵変更/pgpass作成なし。foreground ssh-addへのexecのみ。
  今回helperを実行していない。既存認証の実接続・解錠はNOT_TESTED。
- systemd-draft/*.inは未登録。設定/版固定releaseのplaceholder、dry-run、
  KillMode=control-group、stop timeout、guardを維持。旧probeは参照しない。
- 自動起動、Windows task、1日1回制御、30日より古い補完、自動承認は追加しない。

## D/Eの推奨統合方針（今回は実施しない）

レビューしやすい単位は、(1)設定/ファイル/状態/監督の安全基盤と回帰、
(2)同期コア/範囲/日次、(3)集計と検証、(4)Web、(5)運用ドラフト/文書。
既存未コミット変更を保持し、各コミットで独立テストを実行できる順序にする。
実認証・runtime・snapshot・承認manifest・成果物をstageしない。
PRでは実DB未検証、guard有効、必要な運用レビューを明記。
mainへ直接適用せず、別承認でcommit/push/PR/mergeを行う。

## Fの実DB隔離・配置案（今回は実施しない）

1. 専用の使い捨てDB/role/fixture。実分析DB・本番はallowlistから除外。
2. 本当のPG tx/rollback/commit断線を検証。sourceは専用SELECT権限を別確認。
3. 既存DB/成果物の承認済バックアップ、設定/SSH転送制限と認証の検証を別実施。
4. Gitの承認版から独立releaseを作りreadonly固定。runtimeと認証はrelease外。
   既存実行環境へ直接上書きしない。旧pending/成功記録は検証して明示移行。
5. configはLinux領域0600、runtime0700。コード実行はpython -B、
   実行ファイルは信頼する実体の絶対パスを明示。
6. Webには検証済み24場JSONだけを別承認で配置し、SSH設定等を公開しない。
   Web実行ユーザーとprivate設定/公開データの権限を配置時に設計する。
7. 旧releaseを保持。コードrollbackとDBのINSERT取消を混同しない。
   DBを自動DELETEして戻さない。不明commitは照合して人が判断する。
8. guard解除・タスク/サービス有効化・実環境配置は別承認。
