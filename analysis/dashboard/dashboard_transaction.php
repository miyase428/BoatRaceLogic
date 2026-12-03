<?php
declare(strict_types=1);
require_once __DIR__.'/dashboard_io.php';
/** Real apply control flow, with connection/read/insert/record adapters for isolation tests. */
function dashboardApplyTransaction(string $day,string $sha,array $paths,array $ops): array {
    dashboardAssertClear($paths,$day);
    $persist=$ops['persist']??fn($dir,$name,$record)=>dashboardAtomicJson($dir,$name,$record);
    $id=bin2hex(random_bytes(16));
    $attempt=['date'=>$day,'sha256'=>$sha,'attempt_id'=>$id,'event'=>'attempt_started'];
    // This durable barrier is established before even constructing the DB adapter.
    $persist($paths['state'],'attempt-'.$day.'.json',$attempt);
    $db=null;$commitAttempted=false;$committed=false;
    try {
        $ops['audit']('attempt_started',$attempt);
        $db=$ops['connect']();$ops['begin']($db);
        $ops['preflight']($db);
        $ops['insert']($db);
        $ops['verify']($db,false);
        $ops['audit']('precommit_verified',$attempt);
        $commitAttempted=true;$db->commit();$committed=true;
        $ops['verify']($db,true);
        $ops['audit']('postcommit_verified',$attempt);
        // The receipt is BOTH the final state and the authoritative success audit.
        // No required writes occur after it. Text logs alone never mean completion.
        $receipt=$attempt+['verified'=>true];$receipt['event']='sync_success';
        $persist($paths['state'],'receipt-'.$id.'.json',$receipt);
        return ['status'=>'sync_success','date'=>$day,'attempt_id'=>$id];
    } catch(Throwable $e){
        $state=$committed?'postcommit_failure':($commitAttempted?'commit_result_unknown':'failure');
        try {if($db&&$db->inTransaction())$db->rollBack();}
        catch(Throwable $rollbackError){if(!$commitAttempted&&!$committed)$state='rollback_result_unknown';}
        try{$ops['audit']($state,$attempt);}catch(Throwable $ignored){}
        // Even if all subsequent filesystem writes fail, the initial attempt remains.
        throw new RuntimeException($state,0,$e);
    }
}
