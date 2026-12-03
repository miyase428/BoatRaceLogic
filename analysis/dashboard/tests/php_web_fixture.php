<?php
declare(strict_types=1);
if(extension_loaded('PDO')||function_exists('proc_open')||function_exists('stream_socket_client'))exit(90);
require_once dirname(__DIR__,3).'/web/venue_data.php';
$v=json_decode(stream_get_contents(STDIN),true,512,JSON_THROW_ON_ERROR);
$map=require dirname(__DIR__,3).'/config/place_map.php';$venues=[];
foreach($map as $number=>$code){
 $courses=[];for($i=1;$i<=6;$i++){
  $metric=['count'=>50,'rate'=>.25,'ci95'=>['lower'=>.1,'upper'=>.5]];
  $courses[]=['course'=>$i,'races'=>200,'reference_value'=>false,'first'=>$metric,'top2'=>$metric,'top3'=>$metric];
 }
 $venues[]=['stadium_number'=>sprintf('%02d',$number),'venue_code'=>$code,'venue_name'=>'fixture','period'=>['start_date'=>'2020-01-01','end_date'=>'2020-01-02'],
 'quality'=>['result_races'=>400,'detail_available_races'=>380,'complete_entry_course_races'=>200,'valid_races'=>200,'valid_race_rate'=>.5,'cancelled_pattern_races'=>20,'incomplete_or_inconsistent_races'=>180,'quality_note'=>$v['case']==='xss'?'<script>alert("fixture")</script>':'品質注意'],
 'courses'=>$courses];
}
$data=['schema_version'=>'venue-actual-course-stats/v1','generated_at'=>'2020-01-03T00:00:00+09:00','data_latest_date'=>'2020-01-02','source'=>['database'=>'fixture_analysis'],'aggregation_conditions'=>[],'venues'=>$venues];
switch($v['case']){
 case 'missing':$data=null;break;
 case 'broken':$data=['venues'=>'broken'];break;
 case 'missing-key':unset($data['venues'][0]['quality']);break;
 case 'bad-rate':$data['venues'][0]['courses'][0]['first']['rate']=2;break;
 case 'zero':
  foreach($data['venues'] as &$venue){
   foreach(['result_races','detail_available_races','complete_entry_course_races','valid_races','cancelled_pattern_races','incomplete_or_inconsistent_races'] as $key)$venue['quality'][$key]=0;
   $venue['quality']['valid_race_rate']=null;
   foreach($venue['courses'] as &$c){$c['races']=0;$c['reference_value']=true;foreach(['first','top2','top3'] as $k)$c[$k]=['count'=>0,'rate'=>null,'ci95'=>null];}unset($c);
  }unset($venue);break;
}
echo venueDataRender($v['request'],$data);
