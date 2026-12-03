# STEP 6-C②以降の移植計画・課題台帳

## 工程と依存関係

| 順序 | 対象（旧analysis/基準） | 移植先候補・変更範囲 | 必須テスト |
|---|---|---|---|
| A 今回 | 安全契約・環境設定 | docs/dashboard_*、analysis/dashboard_settings.py、configの架空例 | 独立settingsテストのみ |
| B ② | dashboard_diff_engine.py と sync.phpのmapRows/buildPlan | 純粋コアをanalysis/dashboard/へ。PHP/Python境界と値型を先に固定 | 3表fixture、NULL/型/列順/主キー、changed/destination_only、0〜5艇 |
| C ② | dashboard_sync_prepare.php | analysis/dashboard/取得adapter。設定注入、接続後ID照合、同一source snapshot、トンネル所有管理 | DB/SSHをfake化、列/日付/孤児停止、timeout子孫回収 |
| D ② | dashboard_sync.php | 単日CLIとINSERT/照合adapter。設定readerと純粋コア接続 | fake transaction各境界失敗、commit unknown/pending、hash変更、排他 |
| E ③ | dashboard_sync_range.py | 既存CLI互換を維持、全日preflight→日次確定→後続停止 | 途中失敗、再実行、事前hash/source変化、単日との同等性 |
| F ③ | dashboard_daily_sync.py / calendar.py / probe.write_state | range移植後に日次入口、状態writerを旧prototypeから独立 | JST/30日/基準日/0件/dry-run、状態とDBの不一致 |
| G ④ | build_venue_actual_course_stats.php / validate_venue_actual_course_stats.php | 設定adapter接続後analysis/。place_map共用 | KRY→24場fixture、品質70%とコース100件、Wilson、CSV/schema |
| H ⑤ | web/venue_data.php、GitHubのweb/assets/css/venue_data.cssとjs/venue_data.js | 実データ表示PHPと既存assetを整合、dataの配置契約を固定 | JSON fixture、基本/コース以外の未実装tab、欠損時表示、asset依存 |
| I 別承認 | unlock/setup/単日旧版/systemdドラフト | 重複を即削除せず参照を解消して段階廃止 | 従来認証経路互換、実設定をGitへ含めない |
| J 運用承認後 | 版固定runtime配置とrollback | checkoutから承認版のみ独立releaseへ配置。出力/状態/認証を共有コード外へ | ファイルmanifest照合、旧版復帰、状態互換、既存runtime非上書き |

実DBテストは専用の使い捨てDB・明示opt-in・接続先allowlist・テスト権限とfixtureで隔離。
既存test_dashboard_pg_rollback.phpを既定test discoveryで実行しない。
今回そのテストのコピーも実行も行わない。既存4共通ファイルは原則共有。
Webをplaceholder版へ置換して実データ表示を失わないことが受入条件。

## 課題台帳（実装状態・影響・予定）

| 現状 | 影響 | 分類・予定 |
|---|---|---|
| dailyは直近30日、基準日以降のみ。calendar helperは現dailyに未接続 | 古い未同期日は自動補完されない | STEP 7運用改善、期間拡張は別承認 |
| dailyは同日成功でも再照合 | 追加読取り負荷、日付だけのskipでは遅延追加を失う | STEP 7、再照合頻度の運用仕様を別決定 |
| manifestの署名/主体認証なし | ファイル指定を本人承認と誤認する危険 | 文書で明確化必須。認証/自動承認は別設計 |
| 単日applyはrangeの再取得preflightなし | 承認後source変化を自動再取得しない | 移植必須、各入口の安全条件を統一する案を②で検証 |
| 子プロセスが段階ごと別session、日次TERM後待機無期限 | timeout後の孤立SSHや処理残存 | 移植必須、回収責任とTERM/KILL期限をfakeで検証 |
| 集計器の説明と実接続先が不一致となり得る | 本番を読むと誤解、実際のPDOは分析DB固定 | 集計移植時に説明/設定/実IDを整合。計算式は不変 |
| PHP/Pythonに差分判定の重複 | 型・列順等の判定差 | 移植必須、共通fixtureで契約一致。無検証の一本化禁止 |
| dailyは旧probe.write_state依存 | 旧試験CLIの副作用や停止条件との混同 | 日次移植でwriterを独立、prototypeは別管理 |
| systemdドラフトは旧probe参照 | 失敗時のattempt_date抑止を実同期へ誤使用 | 有効化禁止。STEP 7で共通CLIへ再設計 |
| pg rollbackテストが実分析DBを使用 | 普通のテスト実行で実DB接続 | 移植必須の隔離、今工程は実行禁止 |
| GitHub Webはplaceholder、WSL PHPは実JSON、CSS/JSはGitHub側 | 単純コピーで表示機能・契約を破壊 | Web移植時fixture受入 |
| コミット保留marker・ログ・rename境界の故障 | COMMIT済みでも成功完了と記録できない | 移植必須、保留で停止しDB照合。自動再試行禁止 |

自動起動、30日より古い補完、自動承認、source訂正のUPDATE/DELETEは移植作業から分離。
今回の成果物は設定基盤まで。consumer接続も実行環境への配置も実施しない。

## STEP 6-C②の到達点

同期コア、取得、単日、範囲、日次をanalysis/dashboard/に段階移植した。
純粋diff/calendarはバイト一致、PHP正式コア4関数はバイト一致。
旧probeはstate writerのみ抽出した。環境設定を接続し、基本テストまで完了。
次のSTEP 6-C③は子孫プロセス回収・commit境界・障害と排他の隔離回帰検証。
実行保留ガード解除や実DB試験は検証と別承認を要する。
範囲/日次が今回の移植対象に繰り上がった以外、集計/Web/認証補助は未着手。
