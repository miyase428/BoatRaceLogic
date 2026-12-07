<?php
declare(strict_types=1);
/** Comparison-only replay. No PDO driver, real HTTP, shell, or writer is called. */
$input=json_decode(stream_get_contents(STDIN),true,512,JSON_THROW_ON_ERROR);
$root=realpath(__DIR__.'/../..');
if(($input['mode']??'')!=='isolated-comparison')throw new RuntimeException('COMPARISON_ONLY');
final class ReplayStatement extends PDOStatement {
    private array $rows=[];private int $position=0;
    public function __construct(private string $sql){}
    public function execute(?array $params=null):bool {
        global $input;$params=$params??[];
        $key=hash('sha256',$this->sql."\n".json_encode($params,JSON_UNESCAPED_SLASHES|JSON_UNESCAPED_UNICODE));
        if(!array_key_exists($key,$input['replay']??[])){
            echo json_encode(['query_request'=>['key'=>$key,'sql'=>$this->sql,'params'=>$params]],JSON_THROW_ON_ERROR);exit;
        }
        $this->rows=$input['replay'][$key];$this->position=0;return true;
    }
    public function fetch(int $mode=PDO::FETCH_DEFAULT,int $orientation=PDO::FETCH_ORI_NEXT,int $offset=0):mixed{return $this->rows[$this->position++]??false;}
    public function fetchAll(int $mode=PDO::FETCH_DEFAULT,mixed ...$args):array{return $this->rows;}
    public function fetchColumn(int $column=0):mixed{$row=$this->fetch();return $row===false?false:array_values($row)[$column];}
}
final class ReplayPDO extends PDO {
    public function __construct(){}
    public function prepare(string $query,array $options=[]):PDOStatement|false{return new ReplayStatement($query);}
    public function exec(string $statement):int|false{throw new RuntimeException('NO_SQL_WRITE');}
    public function query(string $query,?int $fetchMode=null,mixed ...$args):PDOStatement|false{throw new RuntimeException('NO_DIRECT_SQL');}
}
function getPDO():PDO{return new ReplayPDO();}
if(isset($input['endpoint'])){
    $allowed=['tenji_api.php','kimarite_api.php','tenji_test.php'];
    if(!in_array($input['endpoint'],$allowed,true))throw new RuntimeException('ENDPOINT_NOT_APPROVED');
    $source=file_get_contents($root.'/public/'.$input['endpoint']);
    if(hash('sha256',$source)!==$input['source_sha256'])throw new RuntimeException('ENDPOINT_SOURCE_CHANGED');
    $bootstrap="require_once __DIR__ . '/../common/db_connect.php';";
    if(substr_count($source,$bootstrap)!==1)throw new RuntimeException('BOOTSTRAP_NOT_EXACT');
    $_GET=$input['params'];$_POST=$input['params'];$_REQUEST=$input['params'];
    eval('?>'.str_replace($bootstrap,'/* isolated PDO replay */',$source));exit;
}
final class FrozenHTTP {
    public $context;private string $data='';private int $position=0;
    public function stream_open($path,$mode,$options,&$opened_path):bool {
        global $input;
        $uri=parse_url($path);$name=basename($uri['path']??'');
        if(!in_array($uri['host']??'',['localhost','192.168.0.208'],true)||!isset($input['responses'][$name]))throw new RuntimeException('HTTP_FALLBACK_FORBIDDEN');
        parse_str($uri['query']??'',$params);
        $opts=is_resource($this->context)?stream_context_get_options($this->context):[];
        if(isset($opts['http']['content']))parse_str($opts['http']['content'],$params);
        $expected=$input['responses'][$name]['params'];ksort($expected);ksort($params);
        if(array_map('strval',$expected)!==array_map('strval',$params))throw new RuntimeException('HTTP_FIXED_PARAMS_MISMATCH');
        $this->data=json_encode($input['responses'][$name]['value'],JSON_THROW_ON_ERROR);return true;
    }
    public function stream_read($count):string{$x=substr($this->data,$this->position,$count);$this->position+=strlen($x);return $x;}
    public function stream_eof():bool{return $this->position>=strlen($this->data);}
    public function stream_stat():array{return [];}
}
stream_wrapper_unregister('http');stream_wrapper_unregister('https');
stream_wrapper_register('http',FrozenHTTP::class);
putenv('BOATRACE_LATE_REPLAY');
require_once $root.'/web/api/ApiClientProduction.php';
require_once $root.'/web/logic/PredictionLogicProduction.php';
require_once $root.'/web/logic/AiWinHeadLogic.php';
require_once $root.'/common/primary_score_calculator.php';
$first=calculatePrimaryScores($input['primary_entries']);
$api=new ApiClientProduction();
[$tenji,$error]=$api->fetchTenji($input['race_code'],$first,substr($input['race_code'],8,3));
if($error!==''||count($tenji)!==6)throw new RuntimeException('FORMAL_SECONDARY_INCOMPLETE');
$byCourse=[];foreach($tenji as $t)$byCourse[(int)$t['tenji_course']]=(int)$t['teiban'];
ksort($byCourse);$inCourse=implode('',$byCourse);
[$kimarite,$kimariteError]=$api->fetchKimarite($input['race_code'],$inCourse);
$test=$api->fetchTenjiTest($input['race_code'],$tenji);
if($kimariteError!==''||count($kimarite)!==6||count($test)!==6)throw new RuntimeException('FORMAL_HISTORY_INCOMPLETE');
$logic=new PredictionLogicProduction();
$final=$logic->buildFinalPredictions($tenji,$kimarite,$test,$first);
$summary=$logic->buildSummary($final);
$summary=(new AiWinHeadLogic())->apply($summary,$final,$input['ai_winrate']);
echo json_encode(['primary'=>$first,'secondary'=>$tenji,'final_predictions'=>$final,'summary'=>$summary,'kimarite'=>$kimarite,'tenji_test'=>$test,'formal_eligible'=>false],JSON_THROW_ON_ERROR|JSON_UNESCAPED_UNICODE);
