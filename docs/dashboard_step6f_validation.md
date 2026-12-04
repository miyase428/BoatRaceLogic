# STEP 6-F 隔離実PostgreSQL検証・配置リハーサル

## 1. 開始時環境・Git
WSL2 Ubuntu-24.04 / miyazaki。mainとHEADはd8f6ef2f3a6661aee7f1cce39d78ed298d27a2c3、treeは51f3766e168d74fb974ae8602f6c9b2986c16dad。開始時Clean、index空。
専用branch codex/wsl-dashboard-integration-validationを作成した。製品ソースは変更せず、検証ハーネスと新規文書・証跡のみ追加。commit/push/PR/mergeは実施しない。

## 2. 隔離方法
既存PostgreSQL17バイナリで新規initdb。試行ごとの/tmp/boat-pg-f6-*、port25479、private Unix socket、listen_addresses=''、TCP待受なし。
fixture_source_f6 / fixture_target_f6 / fixture_restore_f6、fixture_admin / fixture_reader / fixture_writer / fixture_deniedを新規cluster内だけに作成した。
既存PG環境変数を除外し、host/port/database/roleを全接続で明示。実DB名をPDO作成前に拒否。root/所有者/権限/postmasterデータパス/接続後DB・user・port・Unix transportを照合。
fixture専用のlocal trustは0700ソケット領域で隔離し、既存認証とは無関係。秘密情報は使用・コピーしない。

## 3. スキーマ・人工データ
文書の3表・列順・主キーに対応する人工DDL、FK、lane/race番号check、date/race_code index。
初期3日：race_master115、detail483、payout115（合計713）。NULL、引用符を含む日本語文字列、numeric、ゼロ埋めrankを含む。
1日目は69/207/69、6艇未満46レース（3艇23、0艇23）。23場にデータを置き、OMRは0件とした。遅延追加と訂正・日付移動・孤児/重複制約を試験。
実スキーマの型・制約・collationは本番未接続のため未確認。人工DDLの成功を完全互換性としない。

## 4. 正常・異常系
製品dashboardApplyTransaction / insertPlanned / readLocal / buildPlanを実PDOで使用。
同一REPEATABLE READ READ ONLY snapshot、並行した3表commitを旧snapshotが見ないこと、全列照合、再実行、遅延INSERTをPASS。
主キー競合、制約違反、途中失敗、precommit照合失敗、接続断、監査失敗、ROLLBACKと結果不明、postcommit照合失敗を確認。
changed/destination_only/日付不一致は反映前に停止。製品CLIガードは解除・迂回していない。取得adapterとrange preflightは隔離ハーネスを使用し、実SSH/CLI全体の検証とは区別する。

## 5. 権限
sourceのINSERT/UPDATE/DELETE、targetのUPDATE/DELETE/DDL、別schema/別DBアクセスを拒否。targetは3表SELECT/INSERTのみ、schema USAGE/DB CONNECTを付与。権限不足の反映は全件rollback。
実本番ロールの権限は未確認。

## 6. 保留・排他・障害
開始記録保存失敗ではDB接続0回。COMMIT/ROLLBACK不明、COMMIT後検証/監査/receipt保存失敗は保留し、再試行のDB factory呼出0回。
実PGのCOMMIT完了応答をUnix pgwire proxyが受け取ってから、clientへ渡す前に切断した。独立接続で全件COMMIT済みを確認し、製品はcommit_result_unknown、receiptなし、再実行禁止となった。これはadapterで例外だけを投げた試験ではない。
実プロセス間のflock排他、日1確定→日2失敗rollback→日3未実行を確認した。既存101件の模擬障害試験は別集計。

## 7. 集計・Web
製品SQLを実PGで実行し、KRY1場6コース、24場144コースを製品検証器でPASS。
KRYは結果5、有効3、品質率60%、各コース3。OMRは0件/NULL/参考値。JSON・CSV・SHAとWilsonを照合。
生成JSONを製品Web reader/rendererへ渡し、6タブ/6コース、欠損・破損設定、XSSを確認。実生成JSON→製品JavaScriptをoffline DOMで操作して率/CI/切替を確認。
有効6艇だが払戻なしの追加fixtureは、既存2SQLの件数不一致により安全停止した。結合・計算式は変更しない。
実Webサーバー・実ブラウザーpixel・実端末はNOT_TESTED。

## 8. 性能（最終人工環境、ms）
接続source3.375 / target3.377、取得3.666、差分0.479、INSERT345行59.468、COMMIT前照合10.477 / 後9.372。
KRY集計33.955、24場36.852（品質SQL3.839 / コースSQL2.467）、Web読込み1.773。
生成済み人工payloadを再エンコードしてatomic保存：JSON4.659 / CSV4.180。最初のbuild内の各書込みだけを個別測定した値ではない。
実ネットワーク・実データ量の性能へ外挿しない。

## 9. 版固定release
上記commitをgit archiveし、ソース43ファイルを2個の独立slotに配置。相対path/SHA256/mode/commit/tree/schema/state契約/必要環境/試験結果をmanifestに記録した。
未コミットの新規ハーネスをcommit固定releaseとは称しない。2slotは同じcommitなので、異なる歴史的版間の互換性は未検証。
ソース・外部設定・auth参照領域・runtime・snapshot・監査・結果を分離。実環境へ切替なし。

## 10. 復旧
atomicな試験用current切替、旧slot復帰、改変/欠損ファイル、不正manifest、設定schema/state契約不一致の拒否をPASS。
切替失敗時は旧slot維持。audit/attempt/receipt/保留情報とDB内容はswitch/rollback前後で不変。
検証用target DBだけをpg_dumpし、同じ使い捨てclusterの別検証DBにpg_restore。3表116/490/115、全行全列のcanonical JSON SHA一致。これは遅延追加/払戻なし異常fixtureを含む試験後状態。
dump SHA256: 434e46a6a270b590d8e0ae0c393b020a811b5b7a1b9d29931bb1fdde2a9c643e。
既存分析DBのdump/接続/復元なし。コードrollbackで行を削除する処理なし。

## 11. 発見事項・修正
製品ソースの不具合は今回の範囲で検出なし。ハーネスのBEGIN構文、range adapter引数、symlinkを拒否する設定契約に合わせた実行ファイル実体パスを修正した。
失敗3試行の証跡を保存し、成功へ書き換えていない。後処理は同一root inode、postmasterデータパス/UIDを確認してから自分のclusterだけを停止するよう強化した。

## 12–13. テスト集計
- 前回101件：101 PASS / 0 FAIL、同一test ID、11.475秒。
- 今回64項目：64 PASS / 0 FAIL。同期/権限/安全境界51、集計Web4、実排他1、人工DB復元1、配置復旧7。fixture/ファイル境界の項目も含み、64件すべてを実PG SQL試験とは表現しない。
- 構文：Python24 / PHP18 / JS3 PASS。新規ファイルのno-index diff --checkで警告なし。
- 物理障害・本番スキーマ/権限・実運用負荷・実配信/実端末はNOT_TESTED。

## 14–16. 秘密情報・後処理・保全
新規9ファイル（ハーネス・文書・証跡）を含む最終secret scanは候補0・実秘密0。tracked diff --checkと新規全件no-index --checkはPASS。人工dump/出力/runtimeはGit外の専用証跡領域に保存する。
全試行の専用PGは停止済み。専用port/socketと/tmp rootは残存なし。証跡ディレクトリ0700、ファイル0600。
既存ダッシュボード150、backup6、共通4、追跡output88、正式モデル、既存受入manifest対象は不変。既存DB不変の根拠は既存DBへ接続・操作しなかったこと。
既存17/mainは開始・終了時online。journalにWSLライフサイクルに伴うとみられる停止/起動がありPIDも変化した。こちらから既存サービスの停止/再起動/設定変更は実施していない。連続稼働の不変とは断定しない。既存設定ファイルのmtimeは本作業以前。

## 17–18. Git・ガード
main/HEAD/treeは期待値のまま。専用branch、index0、追加ファイルは未コミット。既存追跡ファイルのdiffなし。ガードは全製品CLIで有効。GitHubへの通信・push・PR・mergeなし。

## 19–22. 判定
隔離実DB検証：PASS（上記人工DDL・adapter境界の範囲）。
配置リハーサル：PASS（同じ固定commitの2slot間、実運用未切替）。
残りのSTEP 6-Fの承認取得へ条件付きGO。正式配置・実DB反映・ガード解除・自動同期有効化はNO-GO（別承認と下記受入が必要）。

## 23. 残りのSTEP 6-F・STEP 7 一括計画
1. 新規検証ハーネスをレビューし、別承認のGit統合後にcommit固定で再試験する。実データ/ログ/認証/dumpはstageしない。
2. 別承認で既存分析DBのバックアップと使い捨て復旧を行い、容量・RPO/RTO・復元対象・権限・全列/件数/スキーマ照合を記録する。復旧先から既存DBへの誤接続を拒否する。
3. 本番のread-only SSH/DB権限、転送先制限・拒否経路・HBA・接続時ID・DDL型/制約を最小読取りで確認する。設定/権限は無断変更しない。
4. 実スキーマ互換性、限定日付の実データdry-run、承認manifest・SHA・changed/destination_only・未解決保留・本番負荷を確認する。日付範囲/当日禁止/INSERT専用契約は維持する。
5. 検証済みcommitの正式release manifest、出力/状態/schema互換性、旧版保持とrollback、DB保全復旧、Webサーバー/実端末を受け入れてから、ガード解除・配置・初回反映を個別の明示承認で実施する。自動起動はさらに別承認とする。
6. 朝8:15の正常収集完了をrun ID/対象範囲/件数/完了記録で検知する。固定時刻だけを使わず、有限再試行・保留停止・認証復旧・WSL停止復帰を設計する。30日超補完/自動承認/UPDATE/DELETEは別契約。
7. 展示前予測の追加データ契約・時点/モデル/入力snapshotを固定し、当日処理は履歴同期の当日禁止を黙って緩めず別経路で設計する。対象race_codeの展示転送、Ubuntu/WSL並行処理と正式予測確定の責任を決める。
8. 結果返却は専用受領/検証/atomic確定の契約とし、既存SELECT専用経路に書込権限を追加しない。保存済み予測でWeb/PWAを高速化し、WSL停止時は最後の検証済み表示と鮮度を示す。Strict Forward等への接続は別承認。
9. Ubuntu CodexからWSLへの遠隔検証は到達性/ホスト鍵/専用権限を先に調査する。sshd/firewallを無断有効化しない。共通Git開発ルール・版固定release・環境分離・承認/保留対応を共通化する。

## 保存先
新規Git証跡：docs/dashboard_step6f_results.json、docs/dashboard_step6f_regression_results.json。
人工runtime・dump・配置manifest・全項目結果：
/home/miyazaki/boatrace-dashboard-validation/20261204T090719+0900-f6-12ca37/
過去の失敗試行も同親領域に保存。旧backup/旧証跡は上書きしない。
