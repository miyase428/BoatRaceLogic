<?php
declare(strict_types=1);
// Read-only preparation. No apply capability: approval and a separate apply step are required.
require_once __DIR__.'/dashboard_settings.php';
require_once __DIR__.'/dashboard_process.php';
function stop(string $s): never { throw new RuntimeException($s); }
function dashboardPrepareMain(): int {
$opts=getopt('', ['config:','config-sha256:','date:','include-today']);
$CFG=dashboardLoadSyncSettings($opts['config']??'',$opts['config-sha256']??null,$CONFIG_DIGEST);$PATHS=dashboardPaths($CFG);
$day=$opts['date']??'';
$today=new DateTimeImmutable('today',new DateTimeZone($CFG['timezone']));
dashboardValidateDay($day,true,false,isset($opts['include-today']),$today->format('Y-m-d'));
$date=DateTimeImmutable::createFromFormat('!Y-m-d',$day);
dashboardRuntimeGuard($CFG,'prepare',$day,'prepare',$opts);
 dashboardAssertLiveProfile($CFG);
umask(0077);
$agent=$CFG['ssh']['agent_socket'];
if($agent!==null){
 if(!file_exists($agent)||fileowner($agent)!==posix_geteuid())stop('SSH agent unavailable');
 putenv('SSH_AUTH_SOCK='.$agent);
}else{putenv('SSH_AUTH_SOCK');}
dashboardPrivateFile($CFG['source']['pgpass_file']);
dashboardPrivateFile($CFG['ssh']['identity_file']);
putenv('PGPASSFILE='.$CFG['source']['pgpass_file']);
$endpoint='tcp://127.0.0.1:'.$CFG['source']['port'];
$test=@stream_socket_client($endpoint,$eno,$estr,0.5);
if($test){fclose($test);stop('Tunnel port is already in use');}
$cmd=[$CFG['executables']['ssh'],'-N','-o','BatchMode=yes','-o',
 'ConnectTimeout='.$CFG['timeouts']['connect_seconds'],'-o','ExitOnForwardFailure=yes',
 '-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='.$CFG['ssh']['known_hosts_file'],
 '-o','IdentitiesOnly=yes','-o','IdentityAgent='.($agent??'none'),'-i',$CFG['ssh']['identity_file'],
 '-L','127.0.0.1:'.$CFG['source']['port'].':127.0.0.1:'.$CFG['ssh']['remote_port'],
 $CFG['ssh']['user'].'@'.$CFG['ssh']['host']];
$owned=new DashboardOwnedProcess($CFG,$cmd,$CFG['timeouts']['child_seconds']);
$exitCode=0;
try {
    $ready=false;
    for($i=0;$i<($CFG['timeouts']['connect_seconds']*10);$i++) { if (!$owned->poll()) throw new RuntimeException('SSH authentication or forwarding failed'); $sock=@stream_socket_client($endpoint,$e,$es,0.2); if($sock){fclose($sock);$ready=true;break;} usleep(100000); }
    if(!$ready) throw new RuntimeException('SSH tunnel timeout');
    $opts=[PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION,PDO::ATTR_DEFAULT_FETCH_MODE=>PDO::FETCH_ASSOC];
    $src=new PDO(dashboardDsn($CFG,true),$CFG['source']['user'],null,$opts);
    $src->exec('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY');
    $src->exec("SET LOCAL statement_timeout='".$CFG['timeouts']['statement_seconds']."s'"); $src->exec('SET LOCAL max_parallel_workers_per_gather=0');
    $id=$src->query("SELECT current_database() db,current_user usr,current_setting('transaction_read_only') ro")->fetch();
    if($id!==['db'=>$CFG['source']['database'],'usr'=>$CFG['source']['user'],'ro'=>'on']) throw new RuntimeException('Unexpected source identity');
    $local=new PDO(dashboardDsn($CFG,false),$CFG['analysis']['user'],null,$opts);
    $local->exec('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY');$local->exec('SET LOCAL max_parallel_workers_per_gather=0'); $local->exec("SET LOCAL statement_timeout='".$CFG['timeouts']['statement_seconds']."s'");
    $target=dashboardAssertAnalysisIdentity($local,$CFG,true);
    dashboardExecutionCheckpoint();
    $tables=['race_master','race_result_detail','race_payouts']; $keys=['race_master'=>['race_code'],'race_result_detail'=>['race_code','lane_number'],'race_payouts'=>['race_code']];
    $columns=[];$schema=[];
    foreach($tables as $t) {
        dashboardExecutionCheckpoint();
        $sql="SELECT column_name,data_type,udt_name,is_nullable,column_default,character_maximum_length,numeric_precision,numeric_scale FROM information_schema.columns WHERE table_schema='boat_race' AND table_name=:t ORDER BY ordinal_position";
        $a=$src->prepare($sql);$a->execute(['t'=>$t]);$sc=$a->fetchAll(); $b=$local->prepare($sql);$b->execute(['t'=>$t]);$lc=$b->fetchAll();
        if(!$sc || $sc!==$lc) throw new RuntimeException('Schema mismatch: '.$t);
        $columns[$t]=array_column($sc,'column_name');
        $pk=[];foreach([$src,$local] as $connection){
          $q=$connection->prepare("SELECT pg_get_constraintdef(oid) definition FROM pg_constraint WHERE conrelid=CAST(? AS regclass) AND contype='p'");$q->execute(['boat_race.'.$t]);$pk[]=$q->fetchAll(PDO::FETCH_COLUMN);
        }
        $expected=$t==='race_result_detail'?'PRIMARY KEY (race_code, lane_number)':'PRIMARY KEY (race_code)';
        if($pk[0]!==[$expected]||$pk[0]!==$pk[1])throw new RuntimeException('Primary key mismatch');
        $schema[$t]=['columns'=>$sc,'primary_key'=>$pk[0]];

    }
    $data=[]; $destinationData=[]; $differences=[];
    $prefix=str_replace('-','',$day); $next=$date->modify('+1 day')->format('Ymd');
    foreach($tables as $t) {
        dashboardExecutionCheckpoint();
        $select=implode(',',array_map(fn($c)=>'"'.str_replace('"','""',$c).'"',$columns[$t]));
        $sql=$t==='race_master' ? "SELECT $select FROM boat_race.race_master WHERE race_date=:day ORDER BY race_code" : "SELECT ".implode(',',array_map(fn($c)=>'d."'.str_replace('"','""',$c).'"',$columns[$t]))." FROM boat_race.$t d JOIN boat_race.race_master m ON m.race_code=d.race_code WHERE m.race_date=:day ORDER BY d.race_code".($t==='race_result_detail'?',d.lane_number':'');
        $read=function(PDO $db) use($sql,$day){$st=$db->prepare($sql);$st->execute(['day'=>$day]);return $st->fetchAll();};
        $rows=$read($src);$existing=$read($local);
        if($t==='race_master')foreach(array_merge($rows,$existing) as $master)if(substr($master['race_code'],0,8)!==$prefix)throw new RuntimeException('Master date/code mismatch');
        foreach ([[$src,$rows,'source'],[$local,$existing,'destination']] as [$db,$within,$label]) {
            $count=$db->prepare("SELECT count(*) FROM boat_race.$t WHERE race_code >= :lo AND race_code < :hi");
            $count->execute(['lo'=>$prefix,'hi'=>$next]);
            if ((int)$count->fetchColumn() !== count($within)) throw new RuntimeException("Date/code mismatch or orphan in $label $t");
        }
        $index=function($rows)use($keys,$t){$map=[];foreach($rows as $row){$id=[];foreach($keys[$t] as $key){if(!isset($row[$key]))throw new RuntimeException('Missing key');$id[]=$row[$key];}$k=json_encode($id,JSON_THROW_ON_ERROR);if(isset($map[$k]))throw new RuntimeException('Duplicate key');$map[$k]=$row;}return $map;};
        $sm=$index($rows);$dm=$index($existing);$insert=0;$changed=0;$same=0;$extra=0;
        foreach($sm as $k=>$row){if(!isset($dm[$k]))$insert++;elseif($row===$dm[$k])$same++;else $changed++;}foreach($dm as $k=>$row)if(!isset($sm[$k]))$extra++;
        $data[$t]=$rows;$destinationData[$t]=$existing;$differences[$t]=['source'=>count($rows),'destination'=>count($existing),'insert'=>$insert,'changed'=>$changed,'destination_only'=>$extra,'same'=>$same];
    }
    $codes=[];foreach($data['race_master'] as $row){if($row['race_date']!==$day || substr($row['race_code'],0,8)!==str_replace('-','',$day))throw new RuntimeException('Date/code mismatch');$codes[$row['race_code']]=true;}
    $detailCounts=array_fill_keys(array_keys($codes),0);foreach($data['race_result_detail'] as $row){if(!isset($codes[$row['race_code']]))throw new RuntimeException('Orphan result');$detailCounts[$row['race_code']]++;}foreach($data['race_payouts'] as $row)if(!isset($codes[$row['race_code']]))throw new RuntimeException('Orphan payout');
    dashboardExecutionCheckpoint();
    $src->rollBack();$local->rollBack();
    $out=$PATHS['snapshots'];if(!is_dir($out)||is_link($out))throw new RuntimeException('Unsafe output');
    $run=$out.'/prepare-'.gmdate('Ymd\THis').'-'.bin2hex(random_bytes(4));if(!mkdir($run,0700))throw new RuntimeException('Run directory failed');
    $payload=['date'=>$day,'source'=>$id,'schema'=>$schema,'destination_database'=>$target['db'],'tables'=>$data,'destination_tables'=>$destinationData,'columns'=>$columns,'counts'=>$differences,'under_6'=>count(array_filter($detailCounts,fn($v)=>$v<6))];
    if($day===$today->format('Y-m-d'))$payload['provisional']=true;
    $raw=json_encode($payload,JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES|JSON_THROW_ON_ERROR);$path=$run.'/snapshot.json';dashboardAtomicJson($run,'snapshot.json',$payload,false);$raw=dashboardStableRead($path,true);
    echo json_encode(['status'=>'prepared_not_applied','date'=>$day,'counts'=>$differences,'under_6'=>$payload['under_6'],'snapshot'=>$path,'sha256'=>hash('sha256',$raw)],JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES|JSON_THROW_ON_ERROR),"\n";
} catch(Throwable $e) { fwrite(STDERR,"ERROR: ".get_class($e)."\n"); $exitCode=1; }
finally { $owned->stop(); }
return $exitCode;
}
if(realpath($_SERVER['SCRIPT_FILENAME']??'')===__FILE__){
 try{exit(dashboardPrepareMain());}catch(Throwable $e){fwrite(STDERR,"Preparation stopped: ".get_class($e)."\n");exit(1);}
}

