<?php
declare(strict_types=1);
require_once __DIR__.'/dashboard_settings.php';
function validationFail(string $message): never { fwrite(STDERR, "ERROR: {$message}\n"); exit(1); }
function validationCloseEnough(?float $a, ?float $b): bool { return $a === null && $b === null || ($a !== null && $b !== null && abs($a-$b) < 1e-12); }
function dashboardValidateArtifacts(array $settings,string $mode,string $runDir): array {
$root=dirname(__DIR__,2);
if(!in_array($mode,['all','kry'],true))validationFail('モード不正');
dashboardPath($runDir);
$trial = realpath($runDir);
$base = realpath(dashboardPaths($settings)['output'] . ($mode === 'all' ? '/trial-all' : '/trial-kry'));
if (!$trial || !$base || ($trial !== $base && !str_starts_with($trial, $base . '/'))) validationFail('試験ディレクトリが不正です。');
$input = $trial . ($mode === 'all' ? '/venue_actual_course_stats_v1.json' : '/trial_kry_actual_course_stats_v1.json');
$statsCsv = $trial . '/venue_actual_course_rates.csv';
$qualityCsv = $trial . '/venue_actual_course_quality_audit.csv';
$map = require $root . '/config/place_map.php';
$raw = dashboardStableRead($input,true); if ($raw === false) validationFail('JSONを読み込めません。');
$hashes=json_decode(dashboardStableRead($trial.'/venue_actual_course_stats_v1.sha256.json',true),true,512,JSON_THROW_ON_ERROR);
$required=[basename($input),'venue_actual_course_quality_audit.csv','venue_actual_course_rates.csv','venue_actual_course_quality_audit.md'];
$actual=array_keys($hashes);sort($actual);sort($required);if($actual!==$required)validationFail('SHA256一覧の欠損・混入');

foreach($hashes as $name=>$hash){
 if(basename($name)!==$name||!preg_match('/^[a-f0-9]{64}$/D',$hash)||!hash_equals($hash,hash('sha256',dashboardStableRead($trial.'/'.$name,true))))validationFail('SHA256不一致');
}
$data = json_decode($raw, true, 512, JSON_THROW_ON_ERROR);
if (($data['schema_version'] ?? '') !== 'venue-actual-course-stats/v1') validationFail('schema_versionが不正です。');
foreach (['schema_version','generated_at','data_latest_date','source','aggregation_conditions','venues'] as $key) if (!array_key_exists($key, $data)) validationFail("必須キー欠損: {$key}");
if (($data['source']['database'] ?? null) !== $settings['analysis']['database'] || ($data['source']['schema'] ?? null) !== 'boat_race') validationFail('DB情報が不正です。');
if ($mode === 'kry' && (($data['trial']['is_trial'] ?? null) !== true || ($data['trial']['venue'] ?? null) !== 'KRY')) validationFail('試験メタデータが不正です。');
if ($mode === 'all' && array_key_exists('trial', $data)) validationFail('24場JSONに試験メタデータがあります。');
if (!is_string($data['generated_at']) || strtotime($data['generated_at']) === false || !is_array($data['aggregation_conditions']) || ($data['source']['tables'] ?? null) !== ['race_master','race_result_detail','race_payouts']) validationFail('JSONメタデータが不正です。');
$expectedCount = $mode === 'all' ? 24 : 1;
if (!is_array($data['venues'] ?? null) || count($data['venues']) !== $expectedCount) validationFail('場数が不正です。');
$seen=[]; $courseCount=0;
foreach ($data['venues'] as $venue) {
    $num = (int)($venue['stadium_number'] ?? 0); $code = $venue['venue_code'] ?? '';
    if (!isset($map[$num]) || $map[$num] !== $code) validationFail("場コード不一致: {$num}/{$code}");
    if (isset($seen[$code])) validationFail("場コード重複: {$code}"); $seen[$code]=true;
    if ($mode === 'kry' && $code !== 'KRY') validationFail('桐生以外の場です。');
    foreach (['stadium_number','venue_code','venue_name','period','quality','courses'] as $key) if (!array_key_exists($key, $venue)) validationFail("場の必須キー欠損: {$key}");
    $q=$venue['quality'] ?? []; $valid=(int)($q['valid_races'] ?? -1); $all=(int)($q['result_races'] ?? -1);
    foreach (['result_races','detail_available_races','complete_entry_course_races','valid_races','cancelled_pattern_races','incomplete_or_inconsistent_races'] as $key) if (!isset($q[$key]) || !is_int($q[$key]) || $q[$key] < 0) validationFail("品質件数が不正: {$key}");
    if ($valid < 0 || $all < $valid) validationFail("品質件数が不正: {$code}");
    foreach (['detail_available_races','complete_entry_course_races','cancelled_pattern_races','incomplete_or_inconsistent_races','quality_note','valid_race_rate'] as $key) if (!array_key_exists($key, $q)) validationFail("品質キー欠損: {$key}");
    foreach (['start_date','end_date'] as $key) if (!array_key_exists($key, $venue['period'])) validationFail("期間キー欠損: {$key}");
    if ($valid + $q['cancelled_pattern_races'] + $q['incomplete_or_inconsistent_races'] !== $all || $q['detail_available_races'] > $all || $q['complete_entry_course_races'] > $all) validationFail('品質件数の内訳が不正です。');
    if (!validationCloseEnough($q['valid_race_rate'] ?? null, $all ? $valid/$all : null)) validationFail("品質率が不正: {$code}");
    $courses=$venue['courses'] ?? []; if (count($courses)!==6) validationFail("コース数が不正: {$code}");
    foreach ($courses as $expected=>$course) {
        if ((int)($course['course'] ?? 0) !== $expected+1) validationFail("コース番号が不正: {$code}");
        if(!is_int($course['races']??null))validationFail('件数の型が不正'); $n=(int)($course['races'] ?? -1); if ($n !== $valid) validationFail("分母が有効レース数と不一致: {$code}");
        foreach (['first','top2','top3'] as $metric) {
            $item=$course[$metric] ?? []; if(!is_int($item['count']??null))validationFail('指標件数の型が不正'); $count=(int)($item['count'] ?? -1); $rate=$item['rate'] ?? null;
            if ($count < 0 || $count > $n || !validationCloseEnough($rate, $n ? $count/$n : null)) validationFail("{$metric}の率・件数が不正: {$code}");
            if ($metric === 'top2' && $count < (int)$course['first']['count']) validationFail("2連対が1着未満: {$code}");
            if ($metric === 'top3' && $count < (int)$course['top2']['count']) validationFail("3連対が2連対未満: {$code}");
            if (!array_key_exists('count',$item) || !array_key_exists('rate',$item) || !array_key_exists('ci95',$item)) validationFail('指標キー欠損');
            if ($n > 0) { $ci=$item['ci95']; $z=1.959963984540054; $p=$count/$n; $den=1+$z*$z/$n; $center=($p+$z*$z/(2*$n))/$den; $margin=$z*sqrt($p*(1-$p)/$n+$z*$z/(4*$n*$n))/$den; if (!is_array($ci) || !validationCloseEnough($ci['lower'] ?? null,max(0,$center-$margin)) || !validationCloseEnough($ci['upper'] ?? null,min(1,$center+$margin))) validationFail("{$metric}の信頼区間が不正: {$code}"); } elseif ($item['ci95'] !== null) validationFail('空データの信頼区間が不正です。');
        }
        if ((bool)($course['reference_value'] ?? false) !== ($n < 100)) validationFail("参考値判定が不正: {$code}");
        $courseCount++;
    }
}
foreach ([$statsCsv,$qualityCsv] as $file) if (!is_file($file) || filesize($file) === 0) validationFail("CSVがありません: {$file}");
$statsRows = array_map('str_getcsv', file($statsCsv, FILE_IGNORE_NEW_LINES|FILE_SKIP_EMPTY_LINES));
$qualityRows = array_map('str_getcsv', file($qualityCsv, FILE_IGNORE_NEW_LINES|FILE_SKIP_EMPTY_LINES));
if (count($statsRows)!==$expectedCount*6+1 || count($qualityRows)!==$expectedCount+1) validationFail('CSV行数がJSONと一致しません。');
foreach ($data['venues'] as $vi => $v) {
$code = $v['venue_code'];
$qr = $qualityRows[$vi+1]; $q = $v['quality'];
if (count($qr) !== 13 || (int)$qr[0] !== (int)$v['stadium_number'] || $qr[1] !== $code || $qr[2] !== $v['venue_name']) validationFail('品質CSVの場が一致しません。');
foreach (['result_races'=>3,'detail_available_races'=>4,'complete_entry_course_races'=>5,'valid_races'=>6,'cancelled_pattern_races'=>7,'incomplete_or_inconsistent_races'=>8] as $key=>$col) if ((string)$q[$key] !== $qr[$col]) validationFail('品質CSVの件数が一致しません。');
if (!validationCloseEnough($qr[9] === '' ? null : (float)$qr[9], $q['valid_race_rate']) || $qr[10] !== ($v['period']['start_date'] ?? '') || $qr[11] !== ($v['period']['end_date'] ?? '') || $qr[12] !== $q['quality_note']) validationFail('品質CSVがJSONと一致しません。');
foreach ($v['courses'] as $i => $c) {
    $r = $statsRows[$vi*6+$i+1];
    if ($r[1] !== $code || (int)$r[3] !== $c['course'] || (int)$r[4] !== $c['races']) validationFail('コースCSVがJSONと一致しません。');
    if (count($r)!==18 || (int)$r[0] !== (int)$v['stadium_number'] || $r[2] !== $v['venue_name'] || $r[17] !== ($c['reference_value'] ? 'yes' : 'no')) validationFail('コースCSVの属性が不正です。');
    foreach (['first'=>5,'top2'=>9,'top3'=>13] as $metric=>$col) {
        $m = $c[$metric];
        if ((int)$r[$col] !== $m['count'] || !validationCloseEnough($r[$col+1] === '' ? null : (float)$r[$col+1], $m['rate']) || !validationCloseEnough($r[$col+2] === '' ? null : (float)$r[$col+2], $m['ci95']['lower'] ?? null) || !validationCloseEnough($r[$col+3] === '' ? null : (float)$r[$col+3], $m['ci95']['upper'] ?? null)) validationFail('CSV統計がJSONと一致しません。');
    }
}
}
return ['venues'=>$expectedCount,'courses'=>$courseCount];
}
if(realpath($_SERVER['SCRIPT_FILENAME']??'')===__FILE__){
 try{
  $opts=getopt('',['config:','run-dir:','venue:','all-venues']);
  $settings=dashboardLoadSettings($opts['config']??'',dirname(__DIR__,2));
  $all=isset($opts['all-venues']);if($all===isset($opts['venue'])||(!$all&&$opts['venue']!=='KRY'))validationFail('モード不正');
  echo json_encode(dashboardValidateArtifacts($settings,$all?'all':'kry',$opts['run-dir']??''),JSON_THROW_ON_ERROR)."\n";
 }catch(Throwable $e){fwrite(STDERR,'Validation stopped: '.get_class($e)."\n");exit(1);}
}
