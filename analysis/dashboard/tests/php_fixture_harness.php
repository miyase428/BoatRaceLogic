<?php
declare(strict_types=1);
// Only this fixture harness may be launched by the Python test runner.
// php -n loads no PDO; network/process functions are disabled before startup.
require_once dirname(__DIR__).'/dashboard_settings.php';
require_once dirname(__DIR__).'/dashboard_sync.php';
require_once dirname(__DIR__).'/dashboard_sync_prepare.php';
if(class_exists('PDO')||function_exists('proc_open')||function_exists('stream_socket_client'))exit(90);
try {
    $v=json_decode(stream_get_contents(STDIN),true,512,JSON_THROW_ON_ERROR);
    $action=$v['action'];
    if($action==='profile') {dashboardAssertLiveProfile($v['data']);$result=['ok'=>true];
    }elseif($action==='settings') {
        dashboardLoadSettings($v['path'],$v['checkout']);$result=['ok'=>true];
    }elseif($action==='plan'){
        [$counts,$adds]=buildPlan($v['source'],$v['destination'],$v['date'],$v['columns']);
        $conflict=false;foreach($counts as $c)if($c['changed']||$c['destination_only'])$conflict=true;
        $result=['ok'=>true,'conflict'=>$conflict,'counts'=>$counts];
    }elseif($action==='snapshot'){
        $c=dashboardLoadSettings($v['config'],$v['checkout']);
        dashboardLoadSnapshot($v['path'],$v['sha256'],$v['date'],$c,$v['apply']);
        $result=['ok'=>true];
    }elseif($action==='manifest'){
        $c=dashboardLoadSettings($v['config'],$v['checkout']);
        dashboardManifestItem($v['manifest'],$v['date'],$v['path'],$v['sha256'],$c);
        $result=['ok'=>true];
    }elseif($action==='day'){
        dashboardValidateDay($v['date'],$v['dry'],$v['apply'],$v['include_today'],$v['today']);
        $result=['ok'=>true];
    }elseif($action==='guard'){
        dashboardRuntimeGuard();
    }else{throw new RuntimeException('Unknown fixture action');}
}catch(Throwable $e){$result=['ok'=>false,'error_type'=>get_class($e)];}
echo json_encode($result,JSON_THROW_ON_ERROR)."\n";
