<?php
declare(strict_types=1);
// Standalone validator: no .env, network, process launch or file creation.
function dashboardSettingsError(): never { throw new RuntimeException('Invalid or incomplete dashboard settings'); }
function dashboardKeys(mixed $v, array $keys): void {
    if (!is_array($v)) dashboardSettingsError();
    $a=array_keys($v);sort($a);sort($keys);if($a!==$keys)dashboardSettingsError();
}
function dashboardPath(mixed $v): string {
    if(!is_string($v)||$v==='/'||!str_starts_with($v,'/')||preg_match('/[\x00-\x20\x7f;\\\\]/',$v)||
        str_contains($v,'//')||str_ends_with($v,'/'))dashboardSettingsError();
    foreach(explode('/',$v) as $part)if($part==='.'||$part==='..')dashboardSettingsError();
    for($p=$v;;$p=dirname($p)){if(is_link($p))dashboardSettingsError();if($p==='/')break;}
    return $v;
}
function dashboardWithin(string $p,string $root): bool { return $p===$root||str_starts_with($p,$root.'/'); }
function dashboardIdentifier(mixed $v): void {
    if(!is_string($v)||!preg_match('/^[a-z_][a-z0-9_]{0,62}$/D',$v))dashboardSettingsError();
}
function dashboardInteger(mixed $v,int $lo,int $hi): void { if(!is_int($v)||$v<$lo||$v>$hi)dashboardSettingsError(); }
function dashboardValidateSettings(array $d,string $checkout): array {
    dashboardKeys($d,['version','runtime_root','analysis','source','ssh','timeouts','timezone','executables']);
    if($d['version']!==1)dashboardSettingsError();
    $checkout=dashboardPath($checkout);$runtime=dashboardPath($d['runtime_root']);
    if(dashboardWithin($runtime,$checkout)||dashboardWithin($checkout,$runtime))dashboardSettingsError();
    $a=$d['analysis'];$s=$d['source'];$h=$d['ssh'];
    dashboardKeys($a,['socket_dir','port','database','user']);
    dashboardKeys($s,['host','port','database','user','pgpass_file']);
    dashboardKeys($h,['host','user','identity_file','agent_socket','known_hosts_file','remote_host','remote_port']);
    dashboardPath($a['socket_dir']);
    foreach([$a,$s] as $v){dashboardIdentifier($v['database']);dashboardIdentifier($v['user']);dashboardInteger($v['port'],1,65535);}
    if($a['database']===$s['database']||$s['host']!=='127.0.0.1'||$h['remote_host']!=='127.0.0.1'||$h['remote_port']!==5432)dashboardSettingsError();
    if(!is_string($h['host'])||!preg_match('/^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$/D',$h['host']))dashboardSettingsError();
    dashboardIdentifier($h['user']);
    $paths=[$s['pgpass_file'],$h['identity_file'],$h['known_hosts_file']];
    if($h['agent_socket']!==null)$paths[]=$h['agent_socket'];
    foreach($paths as $p){$p=dashboardPath($p);if(dashboardWithin($p,$checkout)||dashboardWithin($p,$runtime))dashboardSettingsError();}
    dashboardKeys($d['timeouts'],['connect_seconds','statement_seconds','lock_seconds','child_seconds']);
    foreach(['connect_seconds'=>30,'statement_seconds'=>90,'lock_seconds'=>10,'child_seconds'=>120] as $k=>$max)dashboardInteger($d['timeouts'][$k],1,$max);
    $t=$d['timeouts'];
    if($t['lock_seconds']>$t['statement_seconds']||$t['statement_seconds']>=$t['child_seconds']||$t['connect_seconds']>=$t['child_seconds']||$d['timezone']!=='Asia/Tokyo')dashboardSettingsError();
    dashboardKeys($d['executables'],['python','php','ssh']);
    foreach($d['executables'] as $p)dashboardPath($p);
    return $d;
}
// Parse JSON structurally to reject duplicate keys, including escaped equivalents.
// json_decode alone silently accepts the last occurrence.
function dashboardUniqueJson(string $raw): array {
    json_decode($raw,false,64,JSON_THROW_ON_ERROR);
    $i=0;$len=strlen($raw);
    $space=function()use(&$i,$raw,$len){while($i<$len&&str_contains(" \t\r\n",$raw[$i]))$i++;};
    $string=function()use(&$i,$raw,$len):string {
        $start=$i++;while($i<$len){$c=$raw[$i++];if($c==='\\'){$i++;continue;}if($c==='"')return json_decode(substr($raw,$start,$i-$start),true,64,JSON_THROW_ON_ERROR);}
        dashboardSettingsError();
    };
    $value=null;
    $value=function()use(&$value,&$i,$raw,$len,$space,$string):void {
        $space();$c=$raw[$i]??'';
        if($c==='"'){$string();return;}
        if($c==='{'||$c==='['){
            $object=$c==='{';$end=$object?'}':']';$i++;$space();$seen=[];
            if(($raw[$i]??'')===$end){$i++;return;}
            while(true){
                $space();
                if($object){$key=$string();if(array_key_exists($key,$seen))dashboardSettingsError();$seen[$key]=true;$space();$i++;}
                $value();$space();if($raw[$i]===$end){$i++;break;}$i++;
            }return;
        }
        while($i<$len&&!str_contains(",]} \t\r\n",$raw[$i]))$i++;
    };
    $value();
    $obj=json_decode($raw,false,64,JSON_THROW_ON_ERROR);
    if(!$obj instanceof stdClass)dashboardSettingsError();
    // All configuration sections must be JSON objects, not arrays.
    foreach(['analysis','source','ssh','timeouts','executables'] as $k)
        if(isset($obj->$k)&&!$obj->$k instanceof stdClass)dashboardSettingsError();
    return json_decode($raw,true,64,JSON_THROW_ON_ERROR);
}
function dashboardLoadSettings(string $path,string $checkout,?string $expected=null,?string &$generation=null): array {
    try {
        $path=dashboardPath($path);$checkout=dashboardPath($checkout);
        if(dashboardWithin($path,$checkout))dashboardSettingsError();
        $raw=dashboardStableRead($path,true,65536);
        $generation=hash("sha256",$raw);
        if($expected!==null&&!hash_equals($expected,hash('sha256',$raw)))dashboardSettingsError();
        return dashboardValidateSettings(dashboardUniqueJson($raw),$checkout);
    }catch(Throwable $e){dashboardSettingsError();}
}
function dashboardPaths(array $d): array {
    $out=[];foreach(['data','output','reports','snapshots','locks','logs','state'] as $n)$out[$n]=$d['runtime_root'].'/'.$n;
    $out['manifests']=$out['snapshots'].'/manifests';return $out;
}
function dashboardLoadSyncSettings(string $path,?string $digest=null,?string &$generation=null): array {
    $d=dashboardLoadSettings($path,dirname(__DIR__,2),$digest,$generation);$t=$d['timeouts'];
    if($t['connect_seconds']>8||$t['statement_seconds']>30||$t['lock_seconds']>3)dashboardSettingsError();
    return $d;
}
function dashboardRuntimeGuard(?array $config=null,?string $role=null,?string $day=null,?string $mode=null,array $opts=[]): void {
    if($config===null||$role===null||$day===null||$mode===null)
        throw new RuntimeException('Migration is disabled without a verified execution permit');
    require_once __DIR__.'/dashboard_authorization.php';
    $GLOBALS['DASHBOARD_EXECUTION_CONTEXT']=dashboardExecutionSession($config,$role,$day,$mode,$opts);
}

function dashboardDsn(array $d,bool $source): string {
    $c=$source?$d['source']:$d['analysis'];$host=$source?$c['host']:$c['socket_dir'];
    return 'pgsql:host='.$host.';port='.$c['port'].';dbname='.$c['database'].';connect_timeout='.$d['timeouts']['connect_seconds'];
}
function dashboardPrivateFile(string $path): void {
    dashboardPath($path);
    if(!is_file($path)||fileowner($path)!==posix_geteuid()||(fileperms($path)&0777)!==0600)
        throw new RuntimeException('Unsafe authentication file');
}
function dashboardLoadSnapshot(string $path,string $hash,string $day,array $config,bool $apply=true): array {
    $paths=dashboardPaths($config);dashboardPath($path);$resolved=realpath($path);
    if(!$resolved||$resolved!==$path||dirname(dirname($path))!==$paths['snapshots']||
        !str_starts_with(basename(dirname($path)),'prepare-')||basename($path)!=='snapshot.json'||
        !preg_match('/^[a-f0-9]{64}$/D',$hash))throw new RuntimeException('Invalid snapshot reference');
    $raw=dashboardStableRead($path,true);
    if($raw===false||!hash_equals($hash,hash('sha256',$raw)))throw new RuntimeException('Snapshot hash mismatch');
    $s=json_decode($raw,true,512,JSON_THROW_ON_ERROR);
    if(($s['date']??null)!==$day||($apply&&($s['provisional']??false)))throw new RuntimeException('Snapshot date or provisional state mismatch');
    if(($s['source']['db']??null)!==$config['source']['database']||($s['source']['usr']??null)!==$config['source']['user']||
       ($s['source']['ro']??null)!=='on'||($s['destination_database']??null)!==$config['analysis']['database'])
        throw new RuntimeException('Snapshot identity mismatch');
    return $s;
}
function dashboardManifestItem(string $manifest,string $day,string $path,string $hash,array $config,?string $expected=null): void {
    dashboardPath($manifest);$base=dashboardPaths($config)['manifests'];
    if(dirname($manifest)!==$base||!is_file($manifest))throw new RuntimeException('Invalid manifest location');
    $raw=dashboardStableRead($manifest,true);
    if($expected!==null&&!hash_equals($expected,hash('sha256',$raw)))throw new RuntimeException('Manifest generation changed');
    $m=json_decode($raw,true,512,JSON_THROW_ON_ERROR);
    if(($m['format']??null)!=='dashboard-sync-range/v1'||($m['days'][$day]['snapshot']??null)!==$path||
       ($m['days'][$day]['sha256']??null)!==$hash)throw new RuntimeException('Manifest mismatch');
}
function dashboardValidateDay(string $day,bool $dry,bool $apply,bool $includeToday,string $today): void {
    $d=DateTimeImmutable::createFromFormat('!Y-m-d',$day);
    if(!$d||$d->format('Y-m-d')!==$day||$dry===$apply||$day>$today||
       ($day===$today&&(!$dry||!$includeToday)))throw new RuntimeException('Invalid date or mode');
}

require_once __DIR__.'/dashboard_io.php';

function dashboardAssertLiveProfile(array $config): void {
    if(($config['analysis']['database']??null)!=='boatrace_analysis'||
       ($config['source']['database']??null)!=='devdb'||
       ($config['source']['user']??null)!=='boatrace_dashboard_ro')
        throw new RuntimeException('Unexpected live database profile');
}

/** Fail before consuming data or writing rows; config is already structurally validated. */
function dashboardAssertAnalysisIdentity(PDO $db,array $config,bool $readOnly): array {
    $analysis=$config['analysis'];
    dashboardPath($analysis['socket_dir']);
    $id=$db->query("SELECT current_database() db,current_user usr,inet_server_addr() addr,current_setting('transaction_read_only') ro")->fetch(PDO::FETCH_ASSOC);
    if(!is_array($id)||($id['db']??null)!==$analysis['database']||
       ($id['usr']??null)!==$analysis['user']||!array_key_exists('addr',$id)||$id['addr']!==null||
       ($id['ro']??null)!==($readOnly?'on':'off'))
        throw new RuntimeException('Unexpected analysis connection identity');
    return $id;
}
