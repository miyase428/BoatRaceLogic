<?php
declare(strict_types=1);
/** Path and FD identities must agree before and after consuming the same bytes. */
function dashboardStableRead(string $path,bool $private=false,int $limit=16777216): string {
    dashboardPath($path);
    $dirs=[];for($p=dirname($path);;$p=dirname($p)){
        $st=@lstat($p);if(!$st||is_link($p)||($st['mode']&0170000)!==0040000)dashboardSettingsError();
        $dirs[$p]=[$st['dev'],$st['ino']];if($p==='/')break;
    }
    $before=@lstat($path);
    $f=@fopen($path,'rb');if(!$before||!$f)dashboardSettingsError();
    try {
        $st=fstat($f);
        if(($st['mode']&0170000)!==0100000||$st['nlink']!==1||$st['size']>$limit||
            ($private&&(($st['mode']&0777)!==0600||$st['uid']!==posix_geteuid())))dashboardSettingsError();
        if([$before['dev'],$before['ino']]!==[$st['dev'],$st['ino']])dashboardSettingsError();
        $raw=stream_get_contents($f,$limit+1);if($raw===false||strlen($raw)>$limit)dashboardSettingsError();
        clearstatcache(true,$path);$after=@lstat($path);$end=fstat($f);
        foreach(['dev','ino','mode','size','mtime','ctime'] as $k)
            if(!$after||$st[$k]!==$end[$k]||$st[$k]!==$after[$k])dashboardSettingsError();
        foreach($dirs as $p=>$id){clearstatcache(true,$p);$d=@lstat($p);if(!$d||is_link($p)||[$d['dev'],$d['ino']]!==$id)dashboardSettingsError();}
        return $raw;
    }finally{fclose($f);}
}
function dashboardPrivateDirectory(string $path): void {
    dashboardPath($path);$st=@lstat($path);
    if(!$st||($st['mode']&0170000)!==0040000||($st['mode']&0777)!==0700||$st['uid']!==posix_geteuid())
        throw new RuntimeException('Unsafe private runtime directory');
}
function dashboardAtomicBytes(string $dir,string $name,string $raw,?callable $fault=null): void {
    dashboardPrivateDirectory($dir);
    if(basename($name)!==$name)throw new RuntimeException('Unsafe record name');
    $identity=lstat($dir);$temp=$dir.'/.'.$name.'.'.bin2hex(random_bytes(16));$f=null;$published=false;
    try{
        $f=fopen($temp,'x');if(!$f)throw new RuntimeException('Record creation failed');chmod($temp,0600);
        if(fwrite($f,$raw)!==strlen($raw)||!fflush($f)||!fsync($f))throw new RuntimeException('Record persistence failed');
        fclose($f);$f=null;clearstatcache(true,$dir);$after=lstat($dir);
        if([$identity['dev'],$identity['ino']]!==[$after['dev'],$after['ino']]||is_link($dir))
            throw new RuntimeException('Runtime directory changed');
        if($fault)$fault('before_rename',$dir,$name);
        if(!rename($temp,$dir.'/'.$name))throw new RuntimeException('Record finalization failed');
        $published=true;
        if($fault)$fault('after_rename',$dir,$name);
        $d=fopen($dir,'r');try{if(!$d||!fsync($d))throw new RuntimeException('Directory persistence failed');}finally{if($d)fclose($d);}
    }catch(Throwable $e){
        // A receipt whose final persistence failed must never be adopted on restart.
        if($published){
            $quarantine=$dir.'/.incomplete-'.$name.'-'.bin2hex(random_bytes(8));
            if(!rename($dir.'/'.$name,$quarantine))throw new RuntimeException('Cannot quarantine incomplete record',0,$e);
            $d=fopen($dir,'r');try{if(!$d||!fsync($d))throw new RuntimeException('Cannot persist quarantine',0,$e);}finally{if($d)fclose($d);}
        }
        throw $e;
    }finally{
        if(is_resource($f))fclose($f);
        if(is_file($temp))unlink($temp);
    }
}
function dashboardLock(string $directory,string $kind) {
    dashboardPrivateDirectory($directory);
    if(!in_array($kind,['daily','range','single'],true))throw new RuntimeException('Invalid lock scope');
    $root=fopen($directory,'r');
    if(!$root||!flock($root,LOCK_EX|LOCK_NB))throw new RuntimeException('Lock registry busy');
    try{
        $registry=$directory.'/.lock-identities.json';
        $ids=is_file($registry)?json_decode(dashboardStableRead($registry,true),true,512,JSON_THROW_ON_ERROR):[];
        $path=$directory.'/'.$kind;
        if(!isset($ids[$kind])){
            if(file_exists($path))throw new RuntimeException('Unregistered lock directory');
            if(!mkdir($path,0700))throw new RuntimeException('Lock directory failed');
            $st=lstat($path);$ids[$kind]=[$st['dev'],$st['ino']];
            dashboardAtomicJson($directory,'.lock-identities.json',$ids);
        }
        dashboardPrivateDirectory($path);$st=lstat($path);
        if($ids[$kind]!==[$st['dev'],$st['ino']])throw new RuntimeException('Lock directory identity changed');
        $f=fopen($path,'r');
        if(!$f||!flock($f,LOCK_EX|LOCK_NB))throw new RuntimeException('Already running');
        return $f;
    }finally{flock($root,LOCK_UN);fclose($root);}
}
function dashboardAssertLock($handle,string $directory,string $kind): void {
    dashboardPrivateDirectory($directory);$path=$directory.'/'.$kind;dashboardPrivateDirectory($path);
    $a=fstat($handle);$b=lstat($path);
    if([$a['dev'],$a['ino']]!==[$b['dev'],$b['ino']])throw new RuntimeException('Lock identity changed');
}
function dashboardAssertClear(array $paths,?string $day=null): void {
    dashboardPrivateDirectory($paths['state']);
    // Never automatically clear attempts. A completed receipt must match its attempt.
    foreach(glob($paths['state'].'/attempt-*.json') as $path){
        $a=json_decode(dashboardStableRead($path,true),true,512,JSON_THROW_ON_ERROR);
        if(!isset($a['date'],$a['attempt_id'],$a['sha256'])||!is_string($a['attempt_id'])||!preg_match('/^[a-f0-9]{32}$/D',$a['attempt_id'])||!is_string($a['sha256'])||!preg_match('/^[a-f0-9]{64}$/D',$a['sha256'])||!is_string($a['date'])||!preg_match('/^\\d{4}-\\d{2}-\\d{2}$/D',$a['date']))throw new RuntimeException('Corrupt attempt');
        $receipt=$paths['state'].'/receipt-'.$a['attempt_id'].'.json';
        if(!is_file($receipt))throw new RuntimeException('Unresolved synchronization attempt');
        $done=json_decode(dashboardStableRead($receipt,true),true,512,JSON_THROW_ON_ERROR);
        if(($done['verified']??null)!==true||($done['event']??null)!=='sync_success'||($done['attempt_id']??null)!==$a['attempt_id']||
            ($done['date']??null)!==$a['date']||($done['sha256']??null)!==$a['sha256'])
            throw new RuntimeException('Invalid synchronization receipt');
    }
    foreach(glob($paths['state'].'/receipt-*.json') as $path){
        $done=json_decode(dashboardStableRead($path,true),true,512,JSON_THROW_ON_ERROR);
        if(!isset($done['date'])||!is_file($paths['state'].'/attempt-'.$done['date'].'.json'))
            throw new RuntimeException('Orphan receipt');
    }
    foreach(glob($paths['state'].'/commit-pending-*.json') as $p)throw new RuntimeException('Legacy pending result');
    foreach(glob($paths['state'].'/.*') as $p)
        if(is_file($p))throw new RuntimeException('Incomplete persistent record');
}

function dashboardAtomicJson(string $dir,string $name,array $value,bool $newline=true,?callable $fault=null): void {
 dashboardAtomicBytes($dir,$name,json_encode($value,JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES|JSON_THROW_ON_ERROR).($newline?"\n":""),$fault);
}
