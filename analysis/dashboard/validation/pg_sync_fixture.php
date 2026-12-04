<?php
declare(strict_types=1);
require_once __DIR__.'/pg_fixture_common.php';
require_once dirname(__DIR__).'/dashboard_sync.php';
$in=json_decode(stream_get_contents(STDIN),true,512,JSON_THROW_ON_ERROR);
$m=fixtureContext($in);$day=$in['day']??'2020-01-01';$action=$in['action']??'apply';
dashboardValidateDay($day,true,false,false,(new DateTimeImmutable('today',new DateTimeZone('Asia/Tokyo')))->format('Y-m-d'));
$metrics=[];$measure=function(string $key,callable $f)use(&$metrics){$t=hrtime(true);try{return $f();}finally{$metrics[$key]=(hrtime(true)-$t)/1e6;}};
try {
 if($action==='guard'){
  $rejected=0;foreach(['boatrace_analysis','devdb','unapproved_database'] as $name)try{fixtureConnect($m,$name);}catch(Throwable $e){$rejected++;}
  if($rejected!==3)throw new RuntimeException('Guard failed');echo json_encode(['rejected_before_connect'=>$rejected]);exit;
 }
 if($action==='identity'){
  $db=fixtureConnect($m,'fixture_target_f6','fixture_writer');
  $cfg=['analysis'=>['socket_dir'=>$m['root'].'/socket','database'=>'fixture_target_f6','user'=>'fixture_writer']];
  $db->exec('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY');
  $normal=dashboardAssertAnalysisIdentity($db,$cfg,true);$rejected=[];
  foreach(['database'=>'fixture_source_f6','user'=>'fixture_reader','socket_dir'=>'localhost'] as $key=>$value){
   $bad=$cfg;$bad['analysis'][$key]=$value;$reject=false;
   try{dashboardAssertAnalysisIdentity($db,$bad,true);}catch(Throwable $e){$reject=true;}
   $rejected[$key]=$reject;
  }
  $db->rollBack();$db->exec('BEGIN READ WRITE');$reject=false;
  try{dashboardAssertAnalysisIdentity($db,$cfg,true);}catch(Throwable $e){$reject=true;}
  $rejected['read_only']=$reject;dashboardAssertAnalysisIdentity($db,$cfg,false);$db->rollBack();
  echo json_encode(['normal'=>$normal,'rejected'=>$rejected,'writes'=>0]);exit;
 }
 $source=$measure('connect_source_ms',fn()=>fixtureConnect($m,'fixture_source_f6','fixture_reader'));
 $source->exec("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY");
 $source->exec("SET LOCAL statement_timeout='5s'; SET LOCAL max_parallel_workers_per_gather=0");
 $snapshotIds=[];foreach(TABLES as $t)$snapshotIds[]=$source->query('SELECT txid_current_snapshot()::text')->fetchColumn();
 $columns=fixtureColumns($source);
 $rows=$measure('fetch_ms',fn()=>fixtureRows($source,$day));
 if($action==='snapshot-concurrency'){
  $before=$rows;$other=fixtureConnect($m,'fixture_source_f6');
  $other->exec("BEGIN; INSERT INTO boat_race.race_master VALUES('20200106KRY01',NULL,'2020-01-06','人工',1); INSERT INTO boat_race.race_result_detail(race_code,lane_number) VALUES('20200106KRY01',1); INSERT INTO boat_race.race_payouts(race_code) VALUES('20200106KRY01'); COMMIT");
  $stable=$before===fixtureRows($source,$day);$source->rollBack();
  $fresh=fixtureRows(fixtureConnect($m,'fixture_source_f6','fixture_reader'),$day);
  echo json_encode(['stable'=>$stable,'fresh_counts'=>array_values(array_map('count',$fresh))]);exit;
 }
 $sourceIdentity=$source->query("SELECT current_setting('transaction_isolation') iso,current_setting('transaction_read_only') ro")->fetch();
 $source->rollBack();
 $dest=$measure('connect_target_ms',fn()=>fixtureConnect($m,'fixture_target_f6','fixture_writer'));
 $dest->exec('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY');
 dashboardAssertAnalysisIdentity($dest,['analysis'=>['socket_dir'=>$m['root'].'/socket','database'=>'fixture_target_f6','user'=>'fixture_writer']],true);
 $existing=readLocal($dest,$day,$columns);$dest->rollBack();
 [$counts,$adds]=$measure('diff_ms',fn()=>buildPlan($rows,$existing,$day,$columns));
 $under=array_fill_keys(array_column($rows['race_master'],'race_code'),0);
 foreach($rows['race_result_detail'] as $row)$under[$row['race_code']]++;
 $base=['counts'=>$counts,'under_6'=>count(array_filter($under,fn($n)=>$n<6)),'source_identity'=>$sourceIdentity,'same_snapshot'=>count(array_unique($snapshotIds))===1];
 if($action==='compare'){echo json_encode($base+['metrics'=>$metrics],JSON_THROW_ON_ERROR);exit;}
 $scenario=$in['scenario']??'normal';$case=$in['case']??$scenario;$paths=fixturePaths($m['root'],$case);$PATHS=$paths;
 foreach($counts as $c)if($c['changed']||$c['destination_only'])throw new RuntimeException('Conflict detected before transaction');
 $snapPath=$m['root'].'/runtime/'.$case.'/snapshot.json';$raw=json_encode(['date'=>$day,'columns'=>$columns,'tables'=>$rows,'destination_tables'=>$existing],JSON_THROW_ON_ERROR);
 dashboardAtomicBytes(dirname($snapPath),'snapshot.json',$raw);$hash=hash_file('sha256',$snapPath);
 $lock=dashboardLock($paths['locks'],'single');
 $connected=0;$faultClass=null;$state=null;
 try {
  $result=dashboardApplyTransaction($day,$hash,$paths,[
   'persist'=>function($dir,$name,$record)use($scenario){
    if($scenario==='start_storage_fail'&&str_starts_with($name,'attempt-'))throw new RuntimeException('Injected start persistence failure');
    dashboardAtomicJson($dir,$name,$record,true,function($point,$d,$n)use($scenario){
     if($scenario==='receipt_storage_fail'&&str_starts_with($n,'receipt-')&&$point==='after_rename')throw new RuntimeException('Injected receipt persistence failure');
    });
   },
   'audit'=>function($event,$fields)use($scenario){
    if(($scenario==='audit_pre_fail'&&$event==='precommit_verified')||($scenario==='audit_post_fail'&&$event==='postcommit_verified'))throw new RuntimeException('Injected audit failure');
    audit($event,$fields);
   },
   'connect'=>function()use($m,$scenario,&$connected){$connected++;return fixtureConnect($m,'fixture_target_f6',$scenario==='permission_fail'?'fixture_denied':'fixture_writer',$scenario==='commit_response_lost');},
   'begin'=>function($db)use($m,$scenario){$db->exec("BEGIN ISOLATION LEVEL SERIALIZABLE READ WRITE");$db->exec("SET LOCAL statement_timeout='5s'; SET LOCAL lock_timeout='1s'");dashboardAssertAnalysisIdentity($db,['analysis'=>['socket_dir'=>$m['root'].'/socket','database'=>'fixture_target_f6','user'=>$scenario==='permission_fail'?'fixture_denied':'fixture_writer']],false);},
   'preflight'=>function($db)use($rows,$columns,$day,$counts,$snapPath,$hash,$scenario,$m){
    [$now,$unused]=buildPlan($rows,readLocal($db,$day,$columns),$day,$columns);
    if($now!==$counts||!hash_equals($hash,hash('sha256',dashboardStableRead($snapPath,true))))fail('Preflight mismatch');
    if($scenario==='pk_collision'){
     $other=fixtureConnect($m,'fixture_target_f6');
     insertPlanned($other,['race_master'=>[$rows['race_master'][0]],'race_result_detail'=>[],'race_payouts'=>[]],$columns);
    }
   },
   'insert'=>function($db)use($adds,$columns,$scenario,$m,$measure){
    $changes=$adds;
    if($scenario==='constraint_failure')$changes['race_result_detail'][0]['lane_number']=7;
    if($scenario==='precommit_mismatch')$changes['race_payouts']=[];
    $measure('insert_ms',fn()=>insertPlanned($db,$changes,$columns,'boat_race',function($connection,$table)use($scenario,$m){
     if($table==='race_master'&&$scenario==='insert_middle_fail')throw new RuntimeException('Injected middle failure');
     if($table==='race_master'&&in_array($scenario,['rollback_failure','connection_disconnect'],true)){
      $pid=(int)$connection->query('SELECT pg_backend_pid()')->fetchColumn();
      fixtureConnect($m,'fixture_target_f6')->query('SELECT pg_terminate_backend('.$pid.')')->fetchColumn();
      if($scenario==='rollback_failure')throw new RuntimeException('Backend killed before rollback');
     }
    }));
   },
   'verify'=>function($db,$post)use($rows,$day,$columns,$scenario,$measure,$m){
    $measure($post?'postverify_ms':'preverify_ms',function()use($db,$post,$rows,$day,$columns,$scenario,$m){
     if($post)$db->exec('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY');
     dashboardAssertAnalysisIdentity($db,['analysis'=>['socket_dir'=>$m['root'].'/socket','database'=>'fixture_target_f6','user'=>'fixture_writer']],$post);
     [$c,$unused]=buildPlan($rows,readLocal($db,$day,$columns),$day,$columns);
     foreach($c as $count)if($count['insert']||$count['changed']||$count['destination_only'])fail('Verification mismatch');
     if($post)$db->rollBack();
     if($post&&$scenario==='postcommit_mismatch')throw new RuntimeException('Injected postcommit failure');
    });
   }
  ]);
  $state=$result['status'];
 }catch(Throwable $e){$state=$e->getMessage();$faultClass=get_class($e->getPrevious()??$e);}
 finally {flock($lock,LOCK_UN);fclose($lock);}
 $after=fixtureRows(fixtureConnect($m,'fixture_target_f6','fixture_writer'),$day);
 $blocked=false;try{dashboardAssertClear($paths);}catch(Throwable $e){$blocked=true;}
 $retryConnected=0;
 if($blocked){try{dashboardApplyTransaction($day,$hash,$paths,['connect'=>function()use(&$retryConnected){$retryConnected++;throw new RuntimeException('Should not connect');}]);}catch(Throwable $e){}}
 echo json_encode($base+['retry_connected'=>$retryConnected,'status'=>$state,'fault_class'=>$faultClass,'connected'=>$connected,'restart_blocked'=>$blocked,'receipt_count'=>count(glob($paths['state'].'/receipt-*.json')),'actual_counts'=>array_map('count',$after),'actual_equal'=>$rows===$after,'metrics'=>$metrics],JSON_THROW_ON_ERROR);
}catch(Throwable $e){fwrite(STDERR,get_class($e).': '.$e->getMessage()."\n");exit(1);}
