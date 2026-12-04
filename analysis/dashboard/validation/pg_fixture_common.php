<?php
declare(strict_types=1);
/** Explicit opt-in fixture connector. It can only open our newly initialized private cluster. */
function fixtureContext(array $in): array {
 $root=$in['root']??'';
 if(!is_string($root)||!preg_match('~^/tmp/boat-pg-f6-[a-z0-9]+$~D',$root)||is_link($root)||realpath($root)!==$root)
  throw new RuntimeException('Invalid isolated root');
 $st=lstat($root);if($st['uid']!==posix_geteuid()||($st['mode']&0777)!==0700)throw new RuntimeException('Unsafe isolated root');
 $m=json_decode(file_get_contents($root.'/instance.json'),true,512,JSON_THROW_ON_ERROR);
 if(($m['root']??null)!==$root||$m['port']!==25479||!preg_match('/^[a-f0-9]{32}$/D',$m['nonce']??''))throw new RuntimeException('Invalid instance marker');
 $pid=file($root.'/pgdata/postmaster.pid',FILE_IGNORE_NEW_LINES);
 if(($pid[1]??null)!==$root.'/pgdata'||(int)($pid[3]??0)!==$m['port']||!posix_kill((int)$pid[0],0))throw new RuntimeException('Instance identity changed');
 return $m;
}
function fixtureConnect(array $m,string $db,string $user='fixture_admin',bool $proxy=false): PDO {
 if(!in_array($db,['fixture_source_f6','fixture_target_f6','fixture_restore_f6','postgres'],true)||
    !in_array($user,['fixture_admin','fixture_reader','fixture_writer','fixture_denied'],true))
  throw new RuntimeException('Rejected before DB connection');
 $root=$m['root'];$host=$root.($proxy?'/proxy':'/socket');
 if(!is_dir($host)||is_link($host)||($m['port']??0)!==25479)throw new RuntimeException('Rejected endpoint');
 $dbx=new PDO('pgsql:host='.$host.';port=25479;dbname='.$db.';connect_timeout=3',$user,null,[
  PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION,PDO::ATTR_DEFAULT_FETCH_MODE=>PDO::FETCH_ASSOC]);
 $id=$dbx->query("SELECT current_database() db,current_user usr,inet_server_addr() addr,current_setting('port') port")->fetch();
 if($id!==['db'=>$db,'usr'=>$user,'addr'=>null,'port'=>'25479'])throw new RuntimeException('Unexpected instance identity');
 return $dbx;
}
function fixtureColumns(PDO $db): array {
 $out=[];foreach(['race_master','race_result_detail','race_payouts'] as $t){
  $q=$db->prepare("SELECT column_name FROM information_schema.columns WHERE table_schema='boat_race' AND table_name=? ORDER BY ordinal_position");
  $q->execute([$t]);$out[$t]=$q->fetchAll(PDO::FETCH_COLUMN);
 }return $out;
}
function fixtureRows(PDO $db,string $day): array {
 $out=[];foreach(['race_master','race_result_detail','race_payouts'] as $t){
  $sql=$t==='race_master'?'SELECT * FROM boat_race.race_master WHERE race_date=? ORDER BY race_code':
   "SELECT d.* FROM boat_race.$t d JOIN boat_race.race_master m USING(race_code) WHERE m.race_date=? ORDER BY d.race_code".($t==='race_result_detail'?',lane_number':'');
  $q=$db->prepare($sql);$q->execute([$day]);$out[$t]=$q->fetchAll();
 }return $out;
}
function fixturePaths(string $root,string $case): array {
 if(!preg_match('/^[a-z0-9_-]+$/D',$case))throw new RuntimeException('Invalid case');
 $base=$root.'/runtime/'.$case;if(!is_dir($base))mkdir($base,0700,true);
 $out=[];foreach(['state','logs','locks'] as $n){$out[$n]=$base.'/'.$n;if(!is_dir($out[$n]))mkdir($out[$n],0700);}
 return $out;
}
