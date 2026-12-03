<?php
declare(strict_types=1);
if(extension_loaded('PDO')||function_exists('stream_socket_client'))exit(90);
require_once dirname(__DIR__).'/dashboard_process.php';
require_once dirname(__DIR__).'/dashboard_settings.php';
$input=json_decode(stream_get_contents(STDIN),true,512,JSON_THROW_ON_ERROR);
if(!in_array($input['mode'],['normal','duplex','ignore','detached','parent-detached'],true))exit(91);
if($input['mode']==='parent-detached')$GLOBALS['DASHBOARD_LOCK_HANDLE']=dashboardLock(dirname($input['pidfile']),'single');
$config=['executables'=>['python'=>'/usr/bin/python3']];
[$code,$out,$err]=dashboardOwnedRun($config,['/usr/bin/python3','-B',__DIR__.'/process_fixture.py',$input['mode']==='parent-detached'?'detached':$input['mode'],$input['pidfile']],$input['mode']==='parent-detached'?30:1);
echo json_encode(['code'=>$code,'out_bytes'=>strlen($out),'err_bytes'=>strlen($err)])."\n";
