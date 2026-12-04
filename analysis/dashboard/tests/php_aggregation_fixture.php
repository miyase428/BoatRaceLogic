<?php
declare(strict_types=1);
if(extension_loaded('PDO')||function_exists('proc_open')||function_exists('stream_socket_client'))exit(90);
require_once dirname(__DIR__).'/build_venue_actual_course_stats.php';
require_once dirname(__DIR__).'/validate_venue_actual_course_stats.php';
$v=json_decode(stream_get_contents(STDIN),true,512,JSON_THROW_ON_ERROR);
$settings=dashboardLoadSettings($v['config'],dirname(__DIR__,3));$all=$v['all'];$case=$v['case'];
class PDO {
 const ATTR_ERRMODE=1,ERRMODE_EXCEPTION=2,FETCH_ASSOC=3;
 function exec($sql){if(!preg_match('/^(BEGIN|SET)/',$sql))throw new RuntimeException('Unexpected fixture SQL');}
 function query($sql){return new AggregateFixtureStatement($sql);}
 function rollBack(){}
}
class AggregateFixtureStatement {
 function __construct(private string $sql){}
 function fetchColumn(){return 'on';}
 function fetch($mode=null){global $settings,$case;return ['db'=>$case==='wrong-db'?'fixture_wrong':$settings['analysis']['database'],'usr'=>$case==='wrong-user'?'unexpected_user':$settings['analysis']['user'],'addr'=>$case==='wrong-host'?'127.0.0.1':null,'ro'=>$case==='read-write'?'off':'on'];}
 function fetchAll($mode=null){
  global $all,$case;$out=[];
  if($case==='zero')return [];
  foreach($all?VENUE_CODES:[1=>'KRY'] as $code){
   if(str_contains($this->sql,'no_trifecta_payout')){
    $out[]=['venue_code'=>$code,'result_races'=>400,'detail_available_races'=>380,'complete_entry_course_races'=>200,'valid_races'=>200,'cancelled_pattern_races'=>20,'incomplete_or_inconsistent_races'=>180,'first_date'=>'2020-01-01','last_date'=>'2020-01-02'];
    if($case==='null-count')$out[count($out)-1]['valid_races']=null;
   }else{
    for($i=1;$i<=6;$i++){
     if($case==='missing-course'&&$i===6)continue;
     $out[]=['venue_code'=>$code,'course'=>$i,'races'=>200,'first_count'=>$i===1?200:0,'top2_count'=>$i<=2?200:0,'top3_count'=>$i<=3?200:0];
    }
   }
  }return $out;
 }
}
try{
 $result=dashboardBuild($settings,$all,fn()=>new PDO());
 if(in_array($case,['missing-key','null-rate','bad-sha'],true)){
  $data=json_decode(file_get_contents($result['json']),true);
  if($case==='missing-key')unset($data['venues'][0]['quality']);
  if($case==='null-rate')$data['venues'][0]['courses'][0]['first']['rate']=null;
  file_put_contents($result['json'],json_encode($data));
  if($case!=='bad-sha'){
   $hashes=json_decode(file_get_contents($result['manifest']),true);
   $hashes[basename($result['json'])]=hash_file('sha256',$result['json']);
   file_put_contents($result['manifest'],json_encode($hashes));
  }
 }
 if($case==='missing-sha')file_put_contents($result['manifest'],'{}');
 $validated=dashboardValidateArtifacts($settings,$all?'all':'kry',dirname($result['json']));
 $payload=json_decode(file_get_contents($result['json']),true);
 echo json_encode(['validated'=>$validated,'first_venue'=>$payload['venues'][0],'trial'=>isset($payload['trial']),'source'=>$payload['source']])."\n";
}catch(Throwable $e){fwrite(STDERR,get_class($e)."\n");exit(1);}
