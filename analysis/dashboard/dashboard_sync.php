<?php
declare(strict_types=1);
// Single-date, insert-only synchronization. --apply requires a previously reviewed snapshot hash.
require_once __DIR__.'/dashboard_settings.php';
require_once __DIR__.'/dashboard_transaction.php';
require_once __DIR__.'/dashboard_process.php';
const TABLES=['race_master','race_result_detail','race_payouts'];
const KEYS=['race_master'=>['race_code'],'race_result_detail'=>['race_code','lane_number'],'race_payouts'=>['race_code']];
function fail(string $msg): never { throw new RuntimeException($msg); }
function mapRows(array $rows,string $table,string $day,array $cols): array {
    $out=[];$prefix=str_replace('-','',$day);
    foreach($rows as $row){if(!is_array($row)||array_keys($row)!==$cols)fail('列構成不一致: '.$table);$code=$row['race_code']??null;if(!is_string($code)||strlen($code)!==13||substr($code,0,8)!==$prefix)fail('レースコード日付不一致');if($table==='race_master'&&($row['race_date']??null)!==$day)fail('レース日付不一致');$id=[];foreach(KEYS[$table] as $k){if(!isset($row[$k]))fail('主キー欠損');$id[]=(string)$row[$k];}$key=json_encode($id,JSON_THROW_ON_ERROR);if(isset($out[$key]))fail('主キー重複');$out[$key]=$row;}return $out;
}
function buildPlan(array $source,array $dest,string $day,array $columns): array {
    $a=[];$b=[];$counts=[];$adds=[];
    foreach(TABLES as $t){if(!isset($columns[$t],$source[$t],$dest[$t])||!is_array($columns[$t])||!is_array($source[$t])||!is_array($dest[$t]))fail('スナップショット不足');$a[$t]=mapRows($source[$t],$t,$day,$columns[$t]);$b[$t]=mapRows($dest[$t],$t,$day,$columns[$t]);$add=[];$changed=0;$extra=0;$same=0;foreach($a[$t] as $k=>$row){if(!isset($b[$t][$k]))$add[]=$row;elseif($row===$b[$t][$k])$same++;else $changed++;}foreach($b[$t] as $k=>$row)if(!isset($a[$t][$k]))$extra++;$adds[$t]=$add;$counts[$t]=['source'=>count($a[$t]),'destination'=>count($b[$t]),'insert'=>count($add),'changed'=>$changed,'destination_only'=>$extra,'same'=>$same];}
    foreach([$a,$b] as $m){$parent=[];foreach($m['race_master'] as $r)$parent[$r['race_code']]=true;foreach(['race_result_detail','race_payouts'] as $t)foreach($m[$t] as $r)if(!isset($parent[$r['race_code']]))fail('孤児行検出: '.$t);}
    return [$counts,$adds];
}
function readLocal(PDO $db,string $day,array $columns): array {
    $prefix=str_replace('-','',$day);$next=(new DateTimeImmutable($day))->modify('+1 day')->format('Ymd');$out=[];
    foreach(TABLES as $t){$q=$db->prepare("SELECT column_name FROM information_schema.columns WHERE table_schema='boat_race' AND table_name=:t ORDER BY ordinal_position");$q->execute(['t'=>$t]);if($q->fetchAll(PDO::FETCH_COLUMN)!==$columns[$t])fail('分析DBの列構成が変化: '.$t);$order=$t==='race_result_detail'?'race_code,lane_number':'race_code';$q=$db->prepare("SELECT * FROM boat_race.$t WHERE race_code >= :lo AND race_code < :hi ORDER BY $order");$q->execute(['lo'=>$prefix,'hi'=>$next]);$out[$t]=$q->fetchAll();if($t==='race_master'){$q=$db->prepare('SELECT count(*) FROM boat_race.race_master WHERE race_date=:day');$q->execute(['day'=>$day]);if((int)$q->fetchColumn()!==count($out[$t]))fail('分析DBの日付範囲不一致');}}
    return $out;
}
function audit(string $event,array $fields=[]): void {global $PATHS;$f=$PATHS['logs'].'/dashboard-sync.jsonl';$s=json_encode(['time'=>gmdate('c'),'event'=>$event]+$fields,JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES|JSON_THROW_ON_ERROR)."\n";if(file_put_contents($f,$s,FILE_APPEND|LOCK_EX)!==strlen($s))fail('監査ログを書けません');chmod($f,0600);}
function insertPlanned(PDO $db,array $adds,array $columns,string $schema='boat_race',?callable $afterTable=null): void {
 if(!in_array($schema,['boat_race','pg_temp'],true))fail('schema not allowed');
 foreach(TABLES as $t){$cols=$columns[$t];$quoted=array_map(fn($c)=>'"'.str_replace('"','""',$c).'"',$cols);$sql='INSERT INTO '.$schema.'.'.$t.' ('.implode(',',$quoted).') VALUES ('.implode(',',array_fill(0,count($cols),'?')).')';$st=$db->prepare($sql);foreach($adds[$t] as $row)$st->execute(array_values($row));if($afterTable!==null)$afterTable($db,$t);}
}
if (realpath($_SERVER['SCRIPT_FILENAME'] ?? '') === __FILE__) {
$opts=getopt('', ['config:','config-sha256:','date:','dry-run','apply','snapshot:','sha256:','manifest:','manifest-sha256:','include-today']);
try {
 $CFG=dashboardLoadSyncSettings($opts['config']??'',$opts['config-sha256']??null,$CONFIG_DIGEST);
 $PATHS=dashboardPaths($CFG);
 $day=$opts['date']??'';
 $today=(new DateTimeImmutable('today',new DateTimeZone($CFG['timezone'])))->format('Y-m-d');
 dashboardValidateDay($day,isset($opts['dry-run']),isset($opts['apply']),isset($opts['include-today']),$today);
 if(isset($opts['apply'])&&(!isset($opts['snapshot'],$opts['sha256'],$opts['manifest'])))fail('Explicit manifest, snapshot and SHA256 required');
 dashboardRuntimeGuard($CFG,'sync',$day,isset($opts['apply'])?'apply':'dry-run',$opts);
 dashboardAssertLiveProfile($CFG);
} catch(Throwable $e) {fwrite(STDERR,$e->getMessage()."\n");exit(1);}
umask(0077);
$dir=$PATHS['snapshots'];
$lockPath=$PATHS['locks'].'/dashboard-sync.lock';
if(!is_dir($dir)||is_link($dir))fail('Invalid snapshots directory');
// The verified supervisor continuously owns all six legacy/new locks.
$lock=null;dashboardExecutionCheckpoint();
$db=null;$committed=false;$commitAttempted=false;$pending=$PATHS['state'].'/commit-pending-'.$day.'.json';
try {
 audit('start',['date'=>$day,'mode'=>isset($opts['dry-run'])?'dry-run':'apply']);
 dashboardAssertClear($PATHS);
 if(isset($opts['apply']) && file_exists($pending))fail('前回のコミット結果が未確認です。分析DBを照合し、保留記録を確認してください');
 if(isset($opts['dry-run'])){
   $cmd=[$CFG['executables']['php'],__DIR__.'/dashboard_sync_prepare.php','--config',$opts['config'],'--config-sha256',$CONFIG_DIGEST,'--date',$day];if($day===$today)$cmd[]='--include-today';[$rc,$out,$err]=dashboardOwnedRun($CFG,$cmd,$CFG['timeouts']['child_seconds']);if($rc!==0)fail('Preparation failed');$summary=json_decode($out,true,512,JSON_THROW_ON_ERROR);$path=$summary['snapshot'];$hash=$summary['sha256'];
 }else{$path=$opts['snapshot']??'';$hash=$opts['sha256']??'';}
 if(isset($opts['apply']))dashboardManifestItem($opts['manifest'],$day,$path,$hash,$CFG,$opts['manifest-sha256']??null);
 $snap=dashboardLoadSnapshot($path,$hash,$day,$CFG,isset($opts['apply']));
 $resolved=$path;
 [$counts,$adds]=buildPlan($snap['tables']??[],$snap['destination_tables']??[],$day,$snap['columns']??[]);if($counts!==($snap['counts']??null))fail('差分集計不一致');
 $hasConflict=false;foreach($counts as $c)if($c['changed']||$c['destination_only'])$hasConflict=true;
 if(isset($opts['dry-run'])){$result=['status'=>$hasConflict?'conflict_review':'dry_run_pass','date'=>$day,'provisional'=>($snap['provisional']??false),'counts'=>$counts,'under_6'=>$snap['under_6'],'snapshot'=>$resolved,'sha256'=>$hash];audit($result['status'],$result);echo json_encode($result,JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES|JSON_THROW_ON_ERROR)."\n";if($hasConflict)exit(3);exit(0);}
 if($hasConflict)fail('更新・削除候補があるため停止');
 dashboardExecutionCheckpoint();
 $result=dashboardApplyTransaction($day,$hash,$PATHS,[
 'audit'=>function($event,$fields){dashboardExecutionCheckpoint();audit($event,$fields);},
 'connect'=>fn()=>new PDO(dashboardDsn($CFG,false),$CFG['analysis']['user'],null,[PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION,PDO::ATTR_DEFAULT_FETCH_MODE=>PDO::FETCH_ASSOC]),
 'begin'=>function($db)use($CFG){
  $db->exec('BEGIN ISOLATION LEVEL SERIALIZABLE READ WRITE');
  $db->exec("SET LOCAL statement_timeout='".$CFG['timeouts']['statement_seconds']."s'");
  $db->exec("SET LOCAL lock_timeout='".$CFG['timeouts']['lock_seconds']."s'");
  dashboardAssertAnalysisIdentity($db,$CFG,false);
 },
 'preflight'=>function($db)use($snap,$day,$counts,$resolved,$hash){
  dashboardExecutionCheckpoint();
  $actual=readLocal($db,$day,$snap['columns']);
  [$current,$unused]=buildPlan($snap['tables'],$actual,$day,$snap['columns']);
  if($current!==$counts||!hash_equals($hash,hash('sha256',dashboardStableRead($resolved,true))))fail('Preflight mismatch');
 },
 'insert'=>fn($db)=>insertPlanned($db,$adds,$snap['columns']),
 'verify'=>function($db,$post)use($snap,$day,$CFG){
  dashboardExecutionCheckpoint();
  if($post)$db->exec('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY');
  dashboardAssertAnalysisIdentity($db,$CFG,$post);
  $final=readLocal($db,$day,$snap['columns']);
  [$check,$unused]=buildPlan($snap['tables'],$final,$day,$snap['columns']);
  foreach($check as $c)if($c['insert']||$c['changed']||$c['destination_only'])fail('Verification mismatch');
  if($post)$db->rollBack();
 }]);
 echo json_encode($result+['counts'=>$counts],JSON_THROW_ON_ERROR)."\n";

}catch(Throwable $e){$state=$committed?'postcommit_failure':($commitAttempted?'commit_result_unknown':'failure');try{audit($state,['date'=>$day,'reason'=>get_class($e)]);}catch(Throwable $ignored){}fwrite(STDERR,strtoupper($state).': '.get_class($e)."\n");exit(1);}finally{if(is_resource($lock)){flock($lock,LOCK_UN);fclose($lock);}}
}
