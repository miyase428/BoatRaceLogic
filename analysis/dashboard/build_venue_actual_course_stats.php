<?php
declare(strict_types=1);
require_once __DIR__.'/dashboard_settings.php';

/**
 * 全国24場の実進入コース成績を、ローカル分析DBの読み取り専用トランザクションから一度だけ事前集計する。
 * Web画面からは実行しない。出力JSONは静的ファイルとして参照する。
 */

const VENUE_CODES = [
    1 => 'KRY', 2 => 'TDA', 3 => 'EDG', 4 => 'HWJ', 5 => 'TMG', 6 => 'HMN',
    7 => 'GMG', 8 => 'TKN', 9 => 'TSU', 10 => 'MKN', 11 => 'BWK', 12 => 'SME',
    13 => 'AMG', 14 => 'NRT', 15 => 'MRG', 16 => 'KJM', 17 => 'MYJ', 18 => 'TKY',
    19 => 'SMS', 20 => 'WKM', 21 => 'ASY', 22 => 'FKO', 23 => 'KRT', 24 => 'OMR',
];
const VENUE_NAMES = [
    'KRY' => '桐生', 'TDA' => '戸田', 'EDG' => '江戸川', 'HWJ' => '平和島',
    'TMG' => '多摩川', 'HMN' => '浜名湖', 'GMG' => '蒲郡', 'TKN' => '常滑',
    'TSU' => '津', 'MKN' => '三国', 'BWK' => 'びわこ', 'SME' => '住之江',
    'AMG' => '尼崎', 'NRT' => '鳴門', 'MRG' => '丸亀', 'KJM' => '児島',
    'MYJ' => '宮島', 'TKY' => '徳山', 'SMS' => '下関', 'WKM' => '若松',
    'ASY' => '芦屋', 'FKO' => '福岡', 'KRT' => '唐津', 'OMR' => '大村',
];

function fail(string $message): never { fwrite(STDERR, "ERROR: {$message}\n"); exit(1); }
function option(string $name, string $default): string {
    global $argv;
    foreach ($argv as $index => $arg) {
        if ($arg === $name && isset($argv[$index + 1])) return $argv[$index + 1];
    }
    return $default;
}
function wilson(int $successes, int $total): ?array {
    if ($total <= 0) return null;
    $z = 1.959963984540054;
    $p = $successes / $total;
    $den = 1 + ($z * $z / $total);
    $centre = ($p + ($z * $z / (2 * $total))) / $den;
    $margin = ($z / $den) * sqrt(($p * (1 - $p) / $total) + ($z * $z / (4 * $total * $total)));
    return ['lower' => max(0, $centre - $margin), 'upper' => min(1, $centre + $margin)];
}
function rate(?int $numerator, ?int $denominator): ?float {
    return ($denominator === null || $denominator <= 0 || $numerator === null) ? null : $numerator / $denominator;
}
function writeFile(string $path,string $contents,int $mode=0600): void {
 dashboardAtomicBytes(dirname($path),basename($path),$contents);
}
function csv(array $rows): string {
    $stream = fopen('php://temp', 'r+');
    foreach ($rows as $row) fputcsv($stream, $row);
    rewind($stream); return stream_get_contents($stream) ?: '';
}

function dashboardBuild(array $settings,bool $all,callable $connect): array {
$projectRoot=dirname(__DIR__,2);
$selectedCodes=$all?VENUE_CODES:[1=>'KRY'];
$canonicalMap=require $projectRoot.'/config/place_map.php';
if($canonicalMap!==VENUE_CODES)fail('24場コード不一致');
$outputBase=dashboardPaths($settings)['output'];dashboardPrivateDirectory($outputBase);
$outputDir=$outputBase.($all?'/trial-all':'/trial-kry');
if(!is_dir($outputDir)&&!mkdir($outputDir,0700))fail('出力先を作成できません');
dashboardPrivateDirectory($outputDir);
$runDir=$outputDir.'/run-'.gmdate('YmdTHis').'-'.bin2hex(random_bytes(8));
if(!mkdir($runDir,0700))fail('実行先を作成できません');
$outputDir=$reportDir=$runDir;
$pdo=$connect();
$pdo->exec('BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY');
$pdo->exec('SET LOCAL transaction_read_only = on');
$pdo->exec("SET LOCAL statement_timeout = '".$settings['timeouts']['statement_seconds']."s'");
$pdo->exec("SET LOCAL lock_timeout = '".$settings['timeouts']['lock_seconds']."s'");
$pdo->exec("SET LOCAL idle_in_transaction_session_timeout = '120s'");
$pdo->exec('SET LOCAL max_parallel_workers_per_gather = 0');
if($pdo->query('SHOW transaction_read_only')->fetchColumn()!=='on')fail('読取り専用でありません');
$connection=$pdo->query('SELECT current_database() AS db, inet_server_addr() AS addr')->fetch(PDO::FETCH_ASSOC);
if($connection['db']!==$settings['analysis']['database']||$connection['addr']!==null)fail('分析DBのローカル接続ではありません');
$database=$connection['db'];
$codeList = implode(',', array_map(static fn(string $code): string => "'{$code}'", array_values($selectedCodes)));
$perRace = <<<SQL
WITH per_race AS MATERIALIZED (
    SELECT rm.race_code, rm.race_date, substring(rm.race_code from 9 for 3) AS venue_code,
           count(rrd.race_code) AS detail_rows,
           count(*) FILTER (WHERE rrd.entry_course BETWEEN 1 AND 6) AS valid_course_rows,
           count(DISTINCT rrd.entry_course) FILTER (WHERE rrd.entry_course BETWEEN 1 AND 6) AS distinct_courses,
           count(*) FILTER (WHERE rrd.rank ~ '^0?[1-6]$') AS valid_rank_rows,
           count(DISTINCT rrd.rank::integer) FILTER (WHERE rrd.rank ~ '^0?[1-6]$') AS distinct_ranks,
           (rp.trifecta_combination IS NULL) AS no_trifecta_payout
      FROM boat_race.race_master rm
      JOIN boat_race.race_payouts rp ON rp.race_code = rm.race_code
 LEFT JOIN boat_race.race_result_detail rrd ON rrd.race_code = rm.race_code
     WHERE substring(rm.race_code from 9 for 3) IN ({$codeList})
  GROUP BY rm.race_code, rm.race_date, rp.trifecta_combination
), classified AS (
    SELECT *,
           (detail_rows = 6 AND valid_course_rows = 6 AND distinct_courses = 6
            AND valid_rank_rows = 6 AND distinct_ranks = 6) AS is_valid,
           (no_trifecta_payout AND detail_rows = 0) AS is_cancelled_pattern
      FROM per_race
)
SELECT venue_code,
       count(*)::int AS result_races,
       count(*) FILTER (WHERE detail_rows > 0)::int AS detail_available_races,
       count(*) FILTER (WHERE valid_course_rows = 6 AND distinct_courses = 6)::int AS complete_entry_course_races,
       count(*) FILTER (WHERE is_valid)::int AS valid_races,
       count(*) FILTER (WHERE is_cancelled_pattern)::int AS cancelled_pattern_races,
       count(*) FILTER (WHERE NOT is_valid AND NOT is_cancelled_pattern)::int AS incomplete_or_inconsistent_races,
       min(race_date)::text AS first_date, max(race_date)::text AS last_date
  FROM classified
 GROUP BY venue_code
 ORDER BY venue_code
SQL;
$qualityStart = hrtime(true);
$qualityRows = $pdo->query($perRace)->fetchAll(PDO::FETCH_ASSOC);
$qualitySeconds = (hrtime(true) - $qualityStart) / 1e9;

$courseSql = <<<SQL
WITH per_race AS MATERIALIZED (
    SELECT rm.race_code, substring(rm.race_code from 9 for 3) AS venue_code,
           count(rrd.race_code) AS detail_rows,
           count(*) FILTER (WHERE rrd.entry_course BETWEEN 1 AND 6) AS valid_course_rows,
           count(DISTINCT rrd.entry_course) FILTER (WHERE rrd.entry_course BETWEEN 1 AND 6) AS distinct_courses,
           count(*) FILTER (WHERE rrd.rank ~ '^0?[1-6]$') AS valid_rank_rows,
           count(DISTINCT rrd.rank::integer) FILTER (WHERE rrd.rank ~ '^0?[1-6]$') AS distinct_ranks
      FROM boat_race.race_master rm
 LEFT JOIN boat_race.race_result_detail rrd ON rrd.race_code = rm.race_code
     WHERE substring(rm.race_code from 9 for 3) IN ({$codeList})
  GROUP BY rm.race_code
), valid_races AS (
    SELECT race_code, venue_code FROM per_race
     WHERE detail_rows = 6 AND valid_course_rows = 6 AND distinct_courses = 6
       AND valid_rank_rows = 6 AND distinct_ranks = 6
)
SELECT vr.venue_code, rrd.entry_course::int AS course,
       count(*)::int AS races,
       count(*) FILTER (WHERE rrd.rank::int = 1)::int AS first_count,
       count(*) FILTER (WHERE rrd.rank::int <= 2)::int AS top2_count,
       count(*) FILTER (WHERE rrd.rank::int <= 3)::int AS top3_count
  FROM valid_races vr
  JOIN boat_race.race_result_detail rrd ON rrd.race_code = vr.race_code
 GROUP BY vr.venue_code, rrd.entry_course
 ORDER BY vr.venue_code, rrd.entry_course
SQL;
$courseStart = hrtime(true);
$courseRows = $pdo->query($courseSql)->fetchAll(PDO::FETCH_ASSOC);
$courseSeconds = (hrtime(true) - $courseStart) / 1e9;
$pdo->rollBack();

foreach($qualityRows as $row){
 if(!in_array($row['venue_code']??null,$selectedCodes,true))fail('対象外の場');
 foreach(['result_races','detail_available_races','complete_entry_course_races','valid_races','cancelled_pattern_races','incomplete_or_inconsistent_races'] as $key)
  if(!isset($row[$key])||!preg_match('/^\d+$/D',(string)$row[$key]))fail('不正な品質件数');
 if((int)$row['valid_races']+(int)$row['cancelled_pattern_races']+(int)$row['incomplete_or_inconsistent_races']!==(int)$row['result_races'])fail('品質内訳不一致');
}
foreach($courseRows as $row){
 if(!in_array($row['venue_code']??null,$selectedCodes,true))fail('対象外の場');
 foreach(['course','races','first_count','top2_count','top3_count'] as $key)
  if(!isset($row[$key])||!preg_match('/^\d+$/D',(string)$row[$key]))fail('不正なコース件数');
 if((int)$row['course']<1||(int)$row['course']>6||(int)$row['first_count']>(int)$row['top2_count']||(int)$row['top2_count']>(int)$row['top3_count']||(int)$row['top3_count']>(int)$row['races'])fail('不正な指標');
}
$qualityByCode = [];
foreach ($qualityRows as $row) {
    foreach (['result_races','detail_available_races','complete_entry_course_races','valid_races','cancelled_pattern_races','incomplete_or_inconsistent_races'] as $key) $row[$key] = (int)$row[$key];
    if(isset($qualityByCode[$row['venue_code']]))fail('品質場の重複');
    $qualityByCode[$row['venue_code']] = $row;
}
$courseByCode = [];
foreach ($courseRows as $row) {
    foreach (['course','races','first_count','top2_count','top3_count'] as $key) $row[$key] = (int)$row[$key];
    if(isset($courseByCode[$row['venue_code']][$row['course']]))fail('コース重複');
    $courseByCode[$row['venue_code']][$row['course']] = $row;
}

$venues = [];
$qualityCsv = [[
    'stadium_number','venue_code','venue_name','result_races','detail_available_races','complete_entry_course_races','valid_races','cancelled_pattern_races','incomplete_or_inconsistent_races','valid_race_rate','first_date','last_date','quality_note'
]];
$statsCsv = [[
    'stadium_number','venue_code','venue_name','course','races','first_count','first_rate','first_ci95_lower','first_ci95_upper','top2_count','top2_rate','top2_ci95_lower','top2_ci95_upper','top3_count','top3_rate','top3_ci95_lower','top3_ci95_upper','reference_value'
]];
foreach ($selectedCodes as $number => $code) {
    $quality = $qualityByCode[$code] ?? [
        'result_races'=>0, 'detail_available_races'=>0, 'complete_entry_course_races'=>0, 'valid_races'=>0,
        'cancelled_pattern_races'=>0, 'incomplete_or_inconsistent_races'=>0, 'first_date'=>null, 'last_date'=>null,
    ];
    $validRate = rate($quality['valid_races'], $quality['result_races']);
    $qualityNote = $quality['result_races'] === 0 ? 'データ不足' : ($quality['valid_races'] < 100 ? '参考値（有効レース100未満）' : ($validRate !== null && $validRate < 0.7 ? '実進入・着順の充足率が低いため参考値' : '品質条件を満たす'));
    $courses = [];
    for ($course = 1; $course <= 6; $course++) {
        $row = $courseByCode[$code][$course] ?? ['races'=>0,'first_count'=>0,'top2_count'=>0,'top3_count'=>0];
        $n = (int)$row['races'];
        if ($n !== $quality['valid_races']) fail("品質集計とコース集計の件数が不一致: {$code}/{$course}");
        $first = (int)$row['first_count']; $top2 = (int)$row['top2_count']; $top3 = (int)$row['top3_count'];
        $firstCi = wilson($first, $n); $top2Ci = wilson($top2, $n); $top3Ci = wilson($top3, $n);
        $reference = $n < 100;
        $courseData = [
            'course' => $course, 'races' => $n, 'reference_value' => $reference,
            'first' => ['count'=>$first,'rate'=>rate($first,$n),'ci95'=>$firstCi],
            'top2' => ['count'=>$top2,'rate'=>rate($top2,$n),'ci95'=>$top2Ci],
            'top3' => ['count'=>$top3,'rate'=>rate($top3,$n),'ci95'=>$top3Ci],
        ];
        $courses[] = $courseData;
        $statsCsv[] = [$number,$code,VENUE_NAMES[$code],$course,$n,$first,$courseData['first']['rate'],$firstCi['lower'] ?? null,$firstCi['upper'] ?? null,$top2,$courseData['top2']['rate'],$top2Ci['lower'] ?? null,$top2Ci['upper'] ?? null,$top3,$courseData['top3']['rate'],$top3Ci['lower'] ?? null,$top3Ci['upper'] ?? null,$reference ? 'yes':'no'];
    }
    $venues[] = [
        'stadium_number' => str_pad((string)$number, 2, '0', STR_PAD_LEFT),
        'venue_code' => $code, 'venue_name' => VENUE_NAMES[$code],
        'period' => ['start_date'=>$quality['first_date'], 'end_date'=>$quality['last_date']],
        'quality' => [
            'result_races'=>$quality['result_races'], 'detail_available_races'=>$quality['detail_available_races'],
            'complete_entry_course_races'=>$quality['complete_entry_course_races'], 'valid_races'=>$quality['valid_races'],
            'valid_race_rate'=>$validRate, 'cancelled_pattern_races'=>$quality['cancelled_pattern_races'],
            'incomplete_or_inconsistent_races'=>$quality['incomplete_or_inconsistent_races'], 'quality_note'=>$qualityNote,
        ],
        'courses' => $courses,
    ];
    $qualityCsv[] = [$number,$code,VENUE_NAMES[$code],$quality['result_races'],$quality['detail_available_races'],$quality['complete_entry_course_races'],$quality['valid_races'],$quality['cancelled_pattern_races'],$quality['incomplete_or_inconsistent_races'],$validRate,$quality['first_date'],$quality['last_date'],$qualityNote];
}

$latestDates = array_filter(array_map(static fn(array $venue): ?string => $venue['period']['end_date'], $venues));
$payload = [
    'schema_version' => 'venue-actual-course-stats/v1',
    'generated_at' => gmdate('c'),
    'data_latest_date' => $latestDates === [] ? null : max($latestDates),
    'source' => ['database'=>$database,'schema'=>'boat_race','tables'=>['race_master','race_result_detail','race_payouts']],
    'aggregation_conditions' => [
        'actual_course_column'=>'boat_race.race_result_detail.entry_course',
        'frame_column_excluded'=>'boat_race.race_entry.lane_number',
        'eligible_race'=>'6 detail rows; entry_course is uniquely 1..6; normalized rank is uniquely 1..6',
        'rank_normalization'=>'rank values 1..6 and zero-padded 01..06 are normalized to integers',
        'cancelled_pattern'=>'trifecta_combination IS NULL and result detail has zero rows; excluded from valid races',
        'confidence_interval'=>'Wilson score interval, 95%',
        'reference_threshold'=>'course sample under 100 races',
    ],
    'venues' => $venues,
];
if (!$all) $payload['trial'] = ['is_trial'=>true, 'venue'=>'KRY'];
$jsonPath = $outputDir . ($all ? '/venue_actual_course_stats_v1.json' : '/trial_kry_actual_course_stats_v1.json');
$qualityPath = $reportDir . '/venue_actual_course_quality_audit.csv';
$statsPath = $reportDir . '/venue_actual_course_rates.csv';
writeFile($jsonPath, json_encode($payload, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_PRETTY_PRINT) . "\n", 0644);
writeFile($qualityPath, csv($qualityCsv));
writeFile($statsPath, csv($statsCsv));

$md = [$all ? '# 全国24場試験・実進入コース集計の品質監査' : '# 桐生試験・実進入コース集計の品質監査', '', "- 生成日時: {$payload['generated_at']}", "- 対象最終日: " . ($payload['data_latest_date'] ?? 'なし'), '- 集計条件: 1レースで実進入1〜6と正規化着順1〜6が各1艇ずつ揃う結果だけを対象', '- `race_entry.lane_number`（枠番）は使用せず、`race_result_detail.entry_course`（実進入コース）を使用', '- `trifecta_combination` がNULLかつ結果詳細0行のレースは中止パターンとして有効集計から除外', '', '| 場 | 結果R | 有効R | 有効率 | 中止パターンR | 不完全・不整合R | 期間 | 注意 |', '| -- | --: | --: | --: | --: | --: | -- | -- |'];
foreach ($venues as $venue) {
    $q=$venue['quality']; $rateText=$q['valid_race_rate']===null ? '—' : number_format($q['valid_race_rate']*100,2).'%';
    $period=($venue['period']['start_date'] ?? '—').'〜'.($venue['period']['end_date'] ?? '—');
    $md[]='| '.$venue['stadium_number'].' '.$venue['venue_name'].' | '.number_format($q['result_races']).' | '.number_format($q['valid_races']).' | '.$rateText.' | '.number_format($q['cancelled_pattern_races']).' | '.number_format($q['incomplete_or_inconsistent_races']).' | '.$period.' | '.$q['quality_note'].' |';
}
$md[]=''; $md[]='## 注意'; $md[]='この集計は過去の確定結果に基づく説明用統計です。現時点の展示風、予想確率、因果効果を示すものではありません。';
writeFile($reportDir . '/venue_actual_course_quality_audit.md', implode("\n", $md)."\n");
$manifest = [];
foreach ([$jsonPath,$qualityPath,$statsPath,$reportDir.'/venue_actual_course_quality_audit.md'] as $path) $manifest[basename($path)] = hash_file('sha256',$path);
writeFile($outputDir . '/venue_actual_course_stats_v1.sha256.json', json_encode($manifest, JSON_PRETTY_PRINT|JSON_UNESCAPED_SLASHES)."\n");
return ['json'=>$jsonPath,'quality_csv'=>$qualityPath,'stats_csv'=>$statsPath,'manifest'=>$outputDir.'/venue_actual_course_stats_v1.sha256.json','venues'=>count($venues),'quality_sql_seconds'=>$qualitySeconds,'course_sql_seconds'=>$courseSeconds];
}
if(realpath($_SERVER['SCRIPT_FILENAME']??'')===__FILE__){
 try{
  $opts=getopt('',['config:','venue:','all-venues']);$settings=dashboardLoadSettings($opts['config']??'',dirname(__DIR__,2));
  $all=isset($opts['all-venues']);if($all===isset($opts['venue'])||(!$all&&$opts['venue']!=='KRY'))fail('モード指定不正');
  dashboardRuntimeGuard();
 dashboardAssertLiveProfile($settings);
  echo json_encode(dashboardBuild($settings,$all,fn()=>new PDO(dashboardDsn($settings,false),$settings['analysis']['user'],null,[PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION])),JSON_THROW_ON_ERROR)."\n";
 }catch(Throwable $e){fwrite(STDERR,'Aggregation stopped: '.get_class($e)."\n");exit(1);}
}
