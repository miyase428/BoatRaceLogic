<?php
declare(strict_types=1);
/** Validate a short-lived supervisor session; an environment path alone is never permission. */
function dashboardExecutionSession(array $cfg,string $role,string $day,string $mode,array $opts=[]): array {
 $path=getenv('BOATRACE_DASHBOARD_SESSION');
 if(!is_string($path)||$path==='')throw new RuntimeException('Migration is disabled without a verified execution permit');
 $lease=json_decode(dashboardStableRead($path,true),true,64,JSON_THROW_ON_ERROR);
 $permitPath=$lease['permit_path']??'';$raw=dashboardStableRead($permitPath,true);$p=json_decode($raw,true,64,JSON_THROW_ON_ERROR);
 $id=$p['approval_id']??'';
 if(!is_string($id)||!preg_match('/^[a-f0-9]{32}$/D',$id)||$path!==$cfg['runtime_root'].'/state/execution-session-'.$id.'.json'||
    ($lease['approval_id']??null)!==$id||!hash_equals($lease['permit_sha256']??'',hash('sha256',$raw))||
    ($p['format']??null)!=='dashboard-execution-permit/v1'||($p['date']??null)!==$day||
    !is_int($p['expires_at']??null)||!is_int($p['not_before']??null)||$p['not_before']>time()||time()>=$p['expires_at']||$p['expires_at']-$p['not_before']>3600)
   throw new RuntimeException('Invalid execution session');
 $pid=$lease['supervisor_pid']??0;$start=$lease['supervisor_start']??'';
 if(!is_int($pid)||$pid<=1||!is_string($start))throw new RuntimeException('Invalid supervisor');
 $ancestor=posix_getpid();$found=false;
 for($n=0;$n<20&&$ancestor>1;$n++){
  $f='/proc/'.$ancestor.'/stat';$text=@file_get_contents($f);if($text===false)break;
  $parts=explode(' ',substr($text,strrpos($text,')')+2));
  if($ancestor===$pid){$found=($parts[19]??null)===$start&&fileowner('/proc/'.$pid)===posix_geteuid();break;}
  $ancestor=(int)($parts[1]??0);
 }
 if(!$found)throw new RuntimeException('Execution supervisor is not a live ancestor');
 $root=dirname(__DIR__,3);
 if(($p['release']['root']??null)!==$root)throw new RuntimeException('Wrong executable release');
 $manifest=json_decode(dashboardStableRead($root.'/metadata/product-manifest.json',true),true,64,JSON_THROW_ON_ERROR);
 if(!hash_equals($p['release']['manifest_sha256']??'',hash('sha256',dashboardStableRead($root.'/metadata/product-manifest.json',true)))||
    ($manifest['commit']??null)!==($p['release']['commit']??null)||($manifest['tree']??null)!==($p['release']['tree']??null))throw new RuntimeException('Release changed');
 foreach($manifest['product_files'] as $rel=>$expected){
  dashboardPath($root.'/source/'.$rel);$bytes=dashboardStableRead($root.'/source/'.$rel);
  if(strlen($bytes)!==$expected['bytes']||!hash_equals($expected['sha256'],hash('sha256',$bytes)))throw new RuntimeException('Product changed');
 }
 if(($opts['config']??null)!==($p['config']['path']??null)||!hash_equals($p['config']['sha256']??'',hash('sha256',dashboardStableRead($p['config']['path'],true))))throw new RuntimeException('Configuration changed');
 $identity=['analysis'=>$cfg['analysis'],'source'=>array_intersect_key($cfg['source'],array_flip(['host','port','database','user'])),'ssh'=>array_intersect_key($cfg['ssh'],array_flip(['host','user','remote_host','remote_port']))];
 if($identity!=$p['identity'])throw new RuntimeException('Unapproved DB identity');
 $attempt=json_decode(dashboardStableRead($cfg['runtime_root'].'/state/execution-attempt-'.$id.'.json',true),true,64,JSON_THROW_ON_ERROR);
 if(($attempt['approval_id']??null)!==$id||($attempt['mode']??null)!==$p['mode']||($attempt['permit_sha256']??null)!==$lease['permit_sha256'])throw new RuntimeException('Approval is not claimed');
 if(file_exists($cfg['runtime_root'].'/state/execution-receipt-'.$id.'.json'))throw new RuntimeException('Approval already completed');
 if(isset($p['policy_authority'])){
  $authority=$p['policy_authority'];
  foreach(['policy','completion','signature','run_attempt'] as $which){
   $item=$authority[$which];if(!hash_equals($item['sha256'],hash('sha256',dashboardStableRead($item['path'],true))))throw new RuntimeException('Policy authority changed');
  }
  $policy=json_decode(dashboardStableRead($authority['policy']['path'],true),true,64,JSON_THROW_ON_ERROR);
  $run=json_decode(dashboardStableRead($authority['run_attempt']['path'],true),true,64,JSON_THROW_ON_ERROR);if(($run['supervisor_pid']??null)!==$pid||($run['supervisor_start']??null)!==$start)throw new RuntimeException('Policy supervisor changed');
  if(($policy['format']??null)!=='dashboard-continuous-policy/v1'||time()>=$policy['expires_at']||time()<$policy['not_before']||$day<$policy['window']['audit_from']||$day>$policy['window']['through'])throw new RuntimeException('Policy scope expired or changed');
  if($p['mode']==='apply'&&(!in_array('insert',$policy['actions'],true)||$day<$policy['window']['insert_from']))throw new RuntimeException('Policy cannot authorize INSERT');
 }
 $phase=$lease['phase']??'';
 $allowed=($role==='sync'&&$mode==='dry-run'&&(($p['mode']==='dry-run'&&$phase==='dry-run')||($p['mode']==='apply'&&$phase==='apply-recheck')))||
          ($role==='prepare'&&$mode==='prepare'&&in_array($phase,['dry-run','apply-recheck'],true))||
          ($role==='sync'&&$mode==='apply'&&$p['mode']==='apply'&&$phase==='apply');
 if(!$allowed)throw new RuntimeException('Mode is not approved');
 if($mode==='apply'){
  foreach(['snapshot'=>'snapshot','manifest'=>'manifest'] as $key=>$field){
   if(($opts[$key]??null)!==($p[$field]['path']??null)||!hash_equals($p[$field]['sha256']??'',hash('sha256',dashboardStableRead($p[$field]['path'],true))))throw new RuntimeException('Apply reference changed');
  }
  if(($opts['sha256']??null)!==$p['snapshot']['sha256']||($opts['manifest-sha256']??null)!==$p['manifest']['sha256'])throw new RuntimeException('Apply hash changed');
 }
 $required=[];
 foreach(['daily-state/daily.lock','dashboard-sync-range.lock','dashboard-sync.lock'] as $rel)$required[]=$p['legacy']['root'].'/output/sync-trial/'.$rel;
 foreach(['daily','range','single'] as $kind)$required[]=$cfg['runtime_root'].'/locks/'.$kind;
 foreach($p['legacy']['guarded_runtime_roots']??[] as $rootPath)foreach(['daily','range','single'] as $kind)$required[]=$rootPath.'/locks/'.$kind;
 $seen=[];
 foreach($lease['locks']??[] as $lock){
  $f=$lock['path'];dashboardPath($f);clearstatcache(true,$f);$st=@lstat($f);
  if(!$st||$st['dev']!==$lock['dev']||$st['ino']!==$lock['ino'])throw new RuntimeException('Execution lock identity changed');
  $h=fopen($f,'r');if(!$h)throw new RuntimeException('Missing held lock');
  try{if(flock($h,LOCK_EX|LOCK_NB)){flock($h,LOCK_UN);throw new RuntimeException('Execution lock is not held');}}finally{fclose($h);}
  $seen[]=$f;
 }
 sort($seen);sort($required);if($seen!==$required)throw new RuntimeException('Incomplete execution fence');
 return ['cfg'=>$cfg,'role'=>$role,'day'=>$day,'mode'=>$mode,'opts'=>$opts,'permit'=>$p];
}
function dashboardExecutionCheckpoint(): void {
 $c=$GLOBALS['DASHBOARD_EXECUTION_CONTEXT']??null;
 if(!is_array($c))throw new RuntimeException('Missing execution context');
 dashboardExecutionSession($c['cfg'],$c['role'],$c['day'],$c['mode'],$c['opts']);
}
