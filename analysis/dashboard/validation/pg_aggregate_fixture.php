<?php
declare(strict_types=1);
require_once __DIR__.'/pg_fixture_common.php';
require_once dirname(__DIR__).'/build_venue_actual_course_stats.php';
require_once dirname(__DIR__).'/validate_venue_actual_course_stats.php';
require_once dirname(__DIR__,3).'/web/venue_data.php';
$in=json_decode(stream_get_contents(STDIN),true,512,JSON_THROW_ON_ERROR);$m=fixtureContext($in);
$root=$m['root'];$settings=json_decode(file_get_contents($root.'/settings/aggregate.json'),true,512,JSON_THROW_ON_ERROR);
$all=($in['mode']??'all')==='all';$start=hrtime(true);
$build=dashboardBuild($settings,$all,fn()=>fixtureConnect($m,'fixture_target_f6','fixture_writer'));
$build['total_ms']=(hrtime(true)-$start)/1e6;
$validated=dashboardValidateArtifacts($settings,$all?'all':'kry',dirname($build['json']));
$d=json_decode(file_get_contents($build['json']),true,512,JSON_THROW_ON_ERROR);
$out=['build'=>$build,'validated'=>$validated,'quality'=>array_column($d['venues'],'quality','venue_code')];
if($all){
 $dir=$settings['runtime_root'].'/data/venue_dashboard';if(!is_dir($dir))mkdir($dir,0700);
 dashboardAtomicBytes($dir,'venue_actual_course_stats_v1.json',file_get_contents($build['json']));
 $t=hrtime(true);$read=venueDataReadDataset($root.'/settings/aggregate.json');$out['web_read_ms']=(hrtime(true)-$t)/1e6;
 if($read===null)throw new RuntimeException('Generated data not accepted by Web');
 $html=venueDataRender(['stadium'=>'01','tab'=>'course'],$read);
 if(substr_count($html,'data-venue-tab data-tab-id=')!==6||substr_count($html,'data-course-select=')!==6||!str_contains($html,'95%信頼区間'))throw new RuntimeException('Web contract mismatch');
 file_put_contents($root.'/runtime/web-fixture.html',$html);
 $missing=venueDataReadDataset(null);$brokenPath=$root.'/settings/broken.json';file_put_contents($brokenPath,'{}');chmod($brokenPath,0600);
 if($missing!==null||venueDataReadDataset($brokenPath)!==null)throw new RuntimeException('Missing data unsafe');
 $xss=$read;$xss['venues'][0]['quality']['quality_note']='<script>fixture_attack</script>';
 $unsafe=venueDataRender(['stadium'=>'01'],$xss);if(str_contains($unsafe,'<script>fixture_attack')||!str_contains($unsafe,'&lt;script&gt;'))throw new RuntimeException('XSS unsafe');
 $t=hrtime(true);dashboardAtomicBytes($root.'/runtime','regenerated-fixture.json',json_encode($d,JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR));$out['json_generation_write_ms']=(hrtime(true)-$t)/1e6;
 $rows=array_map('str_getcsv',file($build['stats_csv'],FILE_IGNORE_NEW_LINES));$t=hrtime(true);dashboardAtomicBytes($root.'/runtime','regenerated-fixture.csv',csv($rows));$out['csv_generation_write_ms']=(hrtime(true)-$t)/1e6;
 $out['web_checks']=['generated_json_load','six_tabs','six_courses','confidence_interval','missing_config','broken_config','escaped_xss'];
}
echo json_encode($out,JSON_THROW_ON_ERROR);
