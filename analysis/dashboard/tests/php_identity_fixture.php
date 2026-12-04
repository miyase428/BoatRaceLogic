<?php
declare(strict_types=1);
// No PDO extension or network functions: the identity query is an inert adapter.
if(extension_loaded('PDO')||function_exists('proc_open')||function_exists('stream_socket_client'))exit(90);
require_once dirname(__DIR__).'/dashboard_sync.php';
class PDO {
 const FETCH_ASSOC=2;
 function __construct(public array $id){}
 function query($sql){if(!str_contains($sql,'current_user')||!str_contains($sql,'inet_server_addr')||!str_contains($sql,'transaction_read_only'))throw new RuntimeException('Incomplete identity query');return new IdentityStatement($this->id);}
}
class IdentityStatement {function __construct(private array $id){}function fetch($mode){return $this->id;}}
$v=json_decode(stream_get_contents(STDIN),true,512,JSON_THROW_ON_ERROR);$config=['analysis'=>['socket_dir'=>'/tmp','database'=>'fixture_target','user'=>'fixture_writer']];
$id=['db'=>'fixture_target','usr'=>'fixture_writer','addr'=>null,'ro'=>($v['readonly']??true)?'on':'off'];
foreach($v['override']??[] as $k=>$value)$id[$k]=$value;
if(isset($v['socket']))$config['analysis']['socket_dir']=$v['socket'];
$inserts=0;$commit=0;$db=new PDO($id);$accepted=false;
try{dashboardAssertAnalysisIdentity($db,$config,$v['readonly']??true);$accepted=true;$inserts++;$commit++;}catch(Throwable $e){}
echo json_encode(['accepted'=>$accepted,'insert_calls'=>$inserts,'commit_calls'=>$commit]);
