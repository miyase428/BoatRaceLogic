<?php
declare(strict_types=1);
/** No Web/HTTP or original common DB loader is included. Comparison-only. */
require_once __DIR__.'/../../common/primary_score_calculator.php';
require_once __DIR__.'/../../web/logic/BaseWinRateLogic.php';
final class FrozenRows extends PDOStatement {
    private array $rows=[];private int $position=0;private $resolver;
    public function __construct(callable $resolver){$this->resolver=$resolver;}
    public function execute(?array $params=null):bool{$this->rows=($this->resolver)($params??[]);$this->position=0;return true;}
    public function fetch(int $mode=PDO::FETCH_DEFAULT,int $orientation=PDO::FETCH_ORI_NEXT,int $offset=0):mixed{return $this->rows[$this->position++]??false;}
    public function fetchAll(int $mode=PDO::FETCH_DEFAULT,mixed ...$args):array{return $this->rows;}
}
final class LocalFrozenPDO extends PDO {
    private array $input;private array $hashes;
    public function __construct(array $config,array $input){
        $socket=$config['socket_dir']??'';$db=$config['database']??'';$port=$config['port']??0;$user=$config['user']??'';$mode=$config['mode']??'';
        if(!is_int($port)||$port<1||$port>65535)throw new RuntimeException('PORT_TYPE_OR_RANGE');
        foreach(array_keys(getenv()) as $envKey)if(str_starts_with($envKey,'PG'))putenv($envKey);
        if($mode==='analysis-readonly'){
            if($socket!=='/run/postgresql'||$db!=='boatrace_analysis'||$port!==5432)throw new RuntimeException('LOCAL_ANALYSIS_IDENTITY');
        }elseif($mode==='isolated-fixture'){
            if(!preg_match('#^/tmp/prerace-integration-[a-f0-9]+/socket$#',$socket)||$db!=='prerace_fixture'||$port===5432)throw new RuntimeException('ISOLATED_IDENTITY');
        }else throw new RuntimeException('EXPLICIT_LOCAL_MODE');
        if(!is_dir($socket)||realpath($socket)!==$socket||!is_string($user)||$user==='')throw new RuntimeException('UNIX_SOCKET_REQUIRED');
        parent::__construct('pgsql:host='.$socket.';port='.$port.';dbname='.$db.';connect_timeout=5;options=\'-c default_transaction_read_only=on -c statement_timeout=90000 -c max_parallel_workers_per_gather=0\'',$user,null,[PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION]);
        parent::exec('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY');
        $dirExpr=$mode==='isolated-fixture'?"current_setting('data_directory')":"NULL::text";
        $identity=parent::query("SELECT current_database() AS db,current_user AS usr,inet_server_addr() AS addr,current_setting('transaction_read_only') AS ro,$dirExpr AS dir")->fetch(PDO::FETCH_ASSOC);
        if($identity['db']!==$db||$identity['usr']!==$user||$identity['addr']!==null||$identity['ro']!=='on'||(($config['data_directory']??null)!==null&&$identity['dir']!==$config['data_directory']))throw new RuntimeException('CONNECTED_IDENTITY_MISMATCH');
        $this->input=$input;$this->hashes=json_decode(file_get_contents(__DIR__.'/../../config/prerace_base_query_hashes.json'),true,512,JSON_THROW_ON_ERROR)['queries'];
    }
    public function exec(string $statement):int|false{throw new RuntimeException('DIRECT_SQL_FORBIDDEN');}
    public function query(string $query,?int $fetchMode=null,mixed ...$fetchModeArgs):PDOStatement|false{throw new RuntimeException('DIRECT_SQL_FORBIDDEN');}
    public function prepare(string $query,array $options=[]):PDOStatement|false{
        $key=array_search(hash('sha256',preg_replace('/\s+/',' ',trim($query))),$this->hashes,true);
        if($key===false)throw new RuntimeException('UNREVIEWED_BASE_QUERY');
        return new FrozenRows(function(array $params)use($key){
            if($key===0){if(($params[0]??'')!==$this->input['race_code'])throw new RuntimeException('TARGET_RACE_MISMATCH');return $this->input['target_rows'];}
            if($key===1){if(($params[0]??'')!==substr($this->input['race_code'],8,3)||($params[1]??'')!==$this->input['race_code'])throw new RuntimeException('VENUE_MISMATCH');return $this->input['venue_prior_rows'];}
            if(($params[1]??'')!==$this->input['race_code'])throw new RuntimeException('HISTORY_TARGET_MISMATCH');return $this->input['player_history_rows'][$params[0]??'']??[];
        });
    }
}
$preracePDO=null;
function getPDO():PDO{global $preracePDO;if(!$preracePDO instanceof PDO)throw new RuntimeException('NO_LOCAL_CONTEXT');return $preracePDO;}
try{
    $input=json_decode(stream_get_contents(STDIN),true,512,JSON_THROW_ON_ERROR);
    if(($input['mode']??'')!=='comparison-only')throw new RuntimeException('PREPARATION_ONLY');
    $preracePDO=new LocalFrozenPDO($input['db_config'],$input);
    $primary=calculatePrimaryScores($input['primary_entries']);$base=(new BaseWinRateLogic())->calculate($input['race_code']);if(($base['error']??'')!=='')throw new RuntimeException('BASE_INPUT_NOT_READY');
    echo json_encode(['status'=>'candidate_comparison','primary'=>$primary,'base_win_rate'=>$base,'course_statistics'=>$input['venue_prior_rows'],'prediction_execution_allowed'=>false],JSON_THROW_ON_ERROR);
}catch(Throwable $e){fwrite(STDERR,json_encode(['status'=>'held','reason'=>get_class($e),'fixture_detail'=>(($input['db_config']['mode']??'')==='isolated-fixture'?$e->getMessage():null)]));exit(2);}
finally{if($preracePDO instanceof PDO&&$preracePDO->inTransaction())$preracePDO->rollBack();}
