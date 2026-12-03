<?php
declare(strict_types=1);
// No PDO extension is loaded. This class is a memory-only adapter, not a driver.
if(extension_loaded('PDO')||function_exists('proc_open')||function_exists('stream_socket_client'))exit(90);
require_once dirname(__DIR__).'/dashboard_sync.php';
$input=json_decode(stream_get_contents(STDIN),true,512,JSON_THROW_ON_ERROR);
$scenario=$input['scenario'];$root=$input['root'];
$day='2026-11-28';
$CFG=['analysis'=>['database'=>'fixture_analysis','socket_dir'=>'/fixture','port'=>1,'user'=>'fixture_local'],'timeouts'=>['connect_seconds'=>1,'statement_seconds'=>1,'lock_seconds'=>1]];
$PATHS=['logs'=>$root.'/logs','state'=>$root.'/state'];
$columns=['race_master'=>['race_code','race_date'],'race_result_detail'=>['race_code','lane_number','rank'],'race_payouts'=>['race_code','trifecta_payout']];
$source=['race_master'=>[['race_code'=>'20261128KRY01','race_date'=>$day]],'race_result_detail'=>[['race_code'=>'20261128KRY01','lane_number'=>1,'rank'=>'1']],'race_payouts'=>[['race_code'=>'20261128KRY01','trifecta_payout'=>null]]];
$empty=array_fill_keys(TABLES,[]);
$snap=['columns'=>$columns,'tables'=>$source];
[$counts,$adds]=buildPlan($source,$empty,$day,$columns);
$resolved=$root.'/snapshot.json';file_put_contents($resolved,'{}');$hash=hash_file('sha256',$resolved);
$pending=$PATHS['state'].'/attempt-'.$day.'.json';
chmod($PATHS['state'],0700);chmod($PATHS['logs'],0700);chmod($resolved,0600);
$lock=fopen($root.'/lock','c');flock($lock,LOCK_EX|LOCK_NB);
$db=null;$committed=false;$commitAttempted=false;
$metrics=['scenario'=>$scenario,'commits'=>0,'rollbacks'=>0,'inserts'=>0,'round'=>0,'persisted_rows'=>0];
class PDO {
 const ATTR_ERRMODE=1,ERRMODE_EXCEPTION=2,ATTR_DEFAULT_FETCH_MODE=3,FETCH_ASSOC=4,FETCH_COLUMN=5;
 public array $rows;public array $persisted;public bool $in=false;
 function __construct(...$args){global $empty;$this->rows=$this->persisted=$empty;}
 function exec($sql){
  global $scenario;
  if(str_starts_with($sql,'BEGIN')){
   if($scenario==='begin_fail')throw new RuntimeException('fixture');
   if($scenario==='post_connect_fail'&&array_sum(array_map('count',$this->persisted)))throw new RuntimeException('fixture');
   $this->in=true;
  }return 0;
 }
 function query($sql){global $CFG;return new FixtureStatement($this,$sql,['db'=>$CFG['analysis']['database'],'addr'=>null]);}
 function prepare($sql){return new FixtureStatement($this,$sql);}
 function inTransaction(){return $this->in;}
 function commit(){
  global $scenario,$metrics,$PATHS;
  $metrics['commits']++;
  if($scenario!=='commit_disconnect_no_apply')$this->persisted=$this->rows;
  $this->in=false;
  if(in_array($scenario,['commit_disconnect_no_apply','commit_response_lost'],true))throw new RuntimeException('fixture');
  if($scenario==='post_log_fail')rename($PATHS['logs'],$PATHS['logs'].'-moved');
  return true;
 }
 function rollBack(){
  global $scenario,$metrics,$PATHS;
  $metrics['rollbacks']++;
  if($scenario==='rollback_fail')throw new RuntimeException('fixture rollback');
  $this->rows=$this->persisted;$this->in=false;
  if($scenario==='verified_rename_fail'&&$metrics['commits'])chmod($PATHS['state'],0500);
  return true;
 }
}
class FixtureStatement {
 public function __construct(public PDO $db,public string $sql,public ?array $value=null){}
 function execute($params=[]){
  global $scenario,$metrics,$columns;
  if(str_starts_with($this->sql,'INSERT')){
   if(!preg_match('/INSERT INTO boat_race\.([a-z_]+)/',$this->sql,$m))throw new RuntimeException('Unexpected fixture SQL');
   $t=$m[1];$metrics['inserts']++;
   if(in_array($scenario,['insert_fail','rollback_fail'],true)&&$metrics['inserts']===2)throw new RuntimeException('fixture insert');
   $this->db->rows[$t][]=array_combine($columns[$t],$params);
  }
 }
 function fetch(){return $this->value;}
 function fetchAll($mode=null){
  global $columns,$scenario,$metrics,$PATHS;
  if(str_contains($this->sql,'information_schema.columns')){
   // readLocal always asks columns in fixed table order; track the query parameter.
   $t=TABLES[$metrics['column_index']??0];
   $metrics['column_index']=(($metrics['column_index']??0)+1)%3;
   if($t==='race_master')$metrics['round']++;
   return $columns[$t];
  }
  preg_match('/FROM boat_race\.([a-z_]+)/',$this->sql,$m);$t=$m[1];
  if($scenario==='preflight_fail'&&$metrics['round']===1&&$t==='race_master')return [['race_code'=>'20261128KRY01','race_date'=>'2026-11-27']];
  if($scenario==='precommit_disconnect'&&$metrics['round']===2)throw new RuntimeException('fixture disconnect');
  if($scenario==='precommit_mismatch'&&$metrics['round']===2&&$t==='race_payouts')return [];
  if($scenario==='post_mismatch'&&$metrics['round']===3&&$t==='race_payouts')return [];
  if($scenario==='pending_fail'&&$metrics['round']===2)chmod($PATHS['state'],0500);
  if($scenario==='pre_log_fail'&&$metrics['round']===2&&!is_dir($PATHS['logs'].'-moved'))rename($PATHS['logs'],$PATHS['logs'].'-moved');
  return $this->db->rows[$t];
 }
 function fetchColumn(){return count($this->db->rows['race_master']);}
}
register_shutdown_function(function()use(&$db,&$metrics,$pending,$PATHS){
 chmod($PATHS['state'],0700);
 $metrics['persisted_rows']=$db?array_sum(array_map('count',$db->persisted)):0;
 $receipts=glob($PATHS['state'].'/receipt-*.json');
 $metrics['pending']=file_exists($pending)&&!$receipts;
 $log=$PATHS['logs'].'/dashboard-sync.jsonl';
 $events=[];
 if(is_file($log))foreach(file($log,FILE_IGNORE_NEW_LINES) as $line){$row=json_decode($line,true);$events[]=$row['event']??'corrupt';}
 if($receipts)$events[]='sync_success';
 $metrics['events']=$events;
 try{dashboardAssertClear($PATHS);$metrics['restart_blocked']=false;}catch(Throwable $e){$metrics['restart_blocked']=true;}
 $metrics['fatal']=error_get_last()['type']??null;
 echo json_encode($metrics,JSON_THROW_ON_ERROR)."\n";
});
// Exercise the real product transaction controller with artificial PDO callbacks.
if($scenario==='pending_fail')chmod($PATHS['state'],0500);
try{
 $result=dashboardApplyTransaction($day,$hash,$PATHS,[
 'persist'=>function($dir,$name,$record)use($scenario){
  if($scenario==='start_storage_fail'&&str_starts_with($name,'attempt-'))throw new RuntimeException('fixture storage');
  dashboardAtomicJson($dir,$name,$record,true,function($point,$dir,$name)use($scenario){
   if($scenario==='receipt_after_publish_fail'&&str_starts_with($name,'receipt-')&&$point==='after_rename')throw new RuntimeException('fixture fsync');
  });
 },
 'audit'=>fn($event,$fields)=>audit($event,$fields),
 'connect'=>fn()=>new PDO(),
 'begin'=>function($connection)use(&$db){$db=$connection;$db->exec('BEGIN ISOLATION LEVEL SERIALIZABLE READ WRITE');},
 'preflight'=>function($db)use($source,$day,$columns,$counts){[$actual,$unused]=buildPlan($source,readLocal($db,$day,$columns),$day,$columns);if($actual!==$counts)fail('fixture preflight');},
 'insert'=>fn($db)=>insertPlanned($db,$adds,$columns),
 'verify'=>function($db,$post)use($source,$day,$columns){
  if($post)$db->exec('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY');
  [$check,$unused]=buildPlan($source,readLocal($db,$day,$columns),$day,$columns);
  foreach($check as $c)if($c['insert']||$c['changed']||$c['destination_only'])fail('fixture verification');
  if($post)$db->rollBack();
 }]);
 echo json_encode($result)."\n";
}catch(Throwable $e){fwrite(STDERR,get_class($e)."\n");exit(1);}
