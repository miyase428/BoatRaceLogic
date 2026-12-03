<?php
declare(strict_types=1);
/** Dedicated supervisor owns the tree; PHP drains both pipes concurrently. */
final class DashboardOwnedProcess {
    private $process;
    private array $pipes=[];
    private string $out='';
    private string $err='';
    private ?int $exit=null;
    public function __construct(array $config,array $command,int $timeout){
        $cmd=[$config['executables']['python'],__DIR__.'/process_supervisor.py','--timeout',(string)$timeout,'--watch-stdin','--',...$command];
        $spec=[0=>['pipe','r'],1=>['pipe','w'],2=>['pipe','w']];
        if(isset($GLOBALS['DASHBOARD_LOCK_HANDLE']))$spec[3]=$GLOBALS['DASHBOARD_LOCK_HANDLE'];
        $this->process=proc_open($cmd,$spec,$this->pipes);
        if(!is_resource($this->process))throw new RuntimeException('Supervisor start failed');
        stream_set_blocking($this->pipes[1],false);stream_set_blocking($this->pipes[2],false);
    }
    public function poll(): bool {
        $read=[];
        foreach([1,2] as $i)if(is_resource($this->pipes[$i])&&!feof($this->pipes[$i]))$read[]=$this->pipes[$i];
        if($read){$w=null;$x=null;@stream_select($read,$w,$x,0,30000);
          foreach($read as $f){$data=fread($f,65536);if($f===$this->pipes[1])$this->out.=$data;else $this->err.=$data;}}
        if(strlen($this->out)+strlen($this->err)>16777216)throw new RuntimeException('Child output limit');
        $s=proc_get_status($this->process);
        if(!$s['running']&&$s['exitcode']>=0)$this->exit=$s['exitcode'];
        return $s['running'];
    }
    public function wait(float $timeout): array {
        $deadline=microtime(true)+$timeout;
        while($this->poll()){
            if(microtime(true)>$deadline)throw new RuntimeException('Supervisor wait timeout');
            usleep(10000);
        }
        // The supervisor has already reaped children before its own exit.
        for($n=0;$n<100;$n++){
            $this->poll();
            if(feof($this->pipes[1])&&feof($this->pipes[2]))break;
        }
        foreach($this->pipes as $f)if(is_resource($f))fclose($f);
        $code=proc_close($this->process);$this->process=null;
        return [$this->exit??$code,$this->out,$this->err];
    }
    public function stop(): array {
        if(!is_resource($this->process))return [$this->exit??0,$this->out,$this->err];
        if(is_resource($this->pipes[0]))fclose($this->pipes[0]);
        // EOF requests graceful supervisor cleanup; timeout escalates its handler.
        try{return $this->wait(5);}
        catch(Throwable $e){proc_terminate($this->process,15);return $this->wait(5);}
    }
}
function dashboardOwnedRun(array $config,array $command,int $timeout): array {
    $owned=new DashboardOwnedProcess($config,$command,$timeout);
    try{return $owned->wait($timeout+5);}
    finally{$owned->stop();}
}
