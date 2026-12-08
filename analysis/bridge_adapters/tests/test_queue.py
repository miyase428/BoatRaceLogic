import copy,json,tempfile,threading,time,unittest
from pathlib import Path
from datetime import datetime,timedelta
from analysis.bridge_adapters.queue import ExhibitionQueue
from analysis.prerace.term_contract import TermError,read_json
from analysis.prerace.generation_store import write_new

class QueueContracts(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix='bridge-fixture-');self.root=Path(self.temp.name);self.root.chmod(0o700)
  self.base=datetime.fromisoformat('2026-12-08T08:00:00+09:00');self.offset=2
  self.clock=lambda:self.base+timedelta(seconds=self.offset)
  self.queue=ExhibitionQueue(self.root/'queue',clock=self.clock)
 def tearDown(self):self.temp.cleanup()
 def ticket(self,number=1,*,version=1,asof=None,deadline=60):
  return {'format':'boatrace-exhibition-queue-fixture/v1','race_code':'20261208KRY'+str(number).zfill(2),'b_generation':'b'*64,'exhibition_generation':str(version)*64,'models_sha256':'c'*64,'as_of':(self.base+timedelta(seconds=version if asof is None else asof)).isoformat(),'deadline_at':(self.base+timedelta(seconds=deadline)).isoformat(),'received_at':(self.base+timedelta(seconds=version)).isoformat()}
 def test_duplicate_no_reexecution(self):
  t=self.ticket();self.queue.enqueue(t);self.queue.enqueue(t);count=[]
  self.queue.run(lambda _:count.append(1)or {'formal_eligible':False})
  self.queue.run(lambda _:count.append(1)or {'formal_eligible':False});self.assertEqual(len(count),1)
 def test_global_parallel_two(self):
  current=0;maximum=0;lock=threading.Lock()
  for n in range(1,5):self.queue.enqueue(self.ticket(n))
  def calculate(t):
   nonlocal current,maximum
   with lock:current+=1;maximum=max(maximum,current)
   time.sleep(.02)
   with lock:current-=1
   return {'formal_eligible':False}
  result=self.queue.run(calculate);self.assertEqual(maximum,2);self.assertEqual(result['max_parallel_jobs'],2)
 def test_deadline_in_queue_skips_calculator(self):
  self.queue.enqueue(self.ticket());self.offset=60
  result=self.queue.run(lambda _:self.fail('expired work started'));self.assertEqual(result['jobs'][0]['status'],'expired')
 def test_deadline_during_work_discards_result(self):
  self.queue.enqueue(self.ticket())
  def work(_):self.offset=60;return {'formal_eligible':False}
  self.assertEqual(self.queue.run(work)['jobs'][0]['status'],'expired')
 def test_running_generation_superseded(self):
  t=self.ticket();self.queue.enqueue(t)
  def work(old):
   self.queue.enqueue(self.ticket(version=2))
   with self.assertRaisesRegex(TermError,'SUPERSEDED'):self.queue.assert_current(old)
   return {'formal_eligible':False}
  first=self.queue.run(work,stop_after=1);self.assertEqual(first['jobs'][0]['status'],'superseded')
  second=self.queue.run(lambda _:{'formal_eligible':False});self.assertEqual(second['jobs'][0]['status'],'completed')
 def test_restart_completed_job_skipped(self):
  self.queue.enqueue(self.ticket());self.queue.run(lambda _:{'formal_eligible':False})
  new=ExhibitionQueue(self.queue.root,clock=self.clock)
  self.assertEqual(new.run(lambda _:self.fail('duplicate'))['jobs'],[])
 def test_known_stop_preserves_queued_jobs(self):
  for n in range(1,4):self.queue.enqueue(self.ticket(n))
  first=self.queue.run(lambda _:{'formal_eligible':False},stop_after=1)
  second=self.queue.run(lambda _:{'formal_eligible':False});self.assertEqual(len(first['jobs'])+len(second['jobs']),3)
 def test_unknown_outcome_blocks_restart(self):
  t=self.ticket();key=self.queue.enqueue(t)['key'];write_new(self.queue.root/'running'/(key+'.json'),{'ARTIFICIAL':'lost process'})
  with self.assertRaisesRegex(TermError,'UNKNOWN_OUTCOME_NO_RETRY'):self.queue.run(lambda _:{'formal_eligible':False})
 def test_authentication_failure_stops_following(self):
  for n in range(1,4):self.queue.enqueue(self.ticket(n))
  def fail(_):raise TermError('BRIDGE_AUTHENTICATION_UNAVAILABLE')
  result=self.queue.run(fail);self.assertLessEqual(len(result['jobs']),2)
  with self.assertRaisesRegex(TermError,'GLOBAL_HOLD_NO_RETRY'):self.queue.run(fail)
 def test_old_generation_rejected(self):
  self.queue.enqueue(self.ticket(version=2))
  with self.assertRaisesRegex(TermError,'OLD_OR_CONFLICTING'):self.queue.enqueue(self.ticket())
 def test_concurrent_runner_rejected(self):
  self.queue.enqueue(self.ticket());entered=threading.Event();release=threading.Event()
  def hold(_):entered.set();release.wait(2);return {'formal_eligible':False}
  thread=threading.Thread(target=lambda:self.queue.run(hold));thread.start();self.assertTrue(entered.wait(1))
  try:
   with self.assertRaises(BlockingIOError):self.queue.run(hold)
  finally:release.set();thread.join(2)
 def test_formal_output_rejected(self):
  self.queue.enqueue(self.ticket());r=self.queue.run(lambda _:{'formal_eligible':True})
  self.assertEqual(r['jobs'][0]['status'],'held')
 def test_parallel_increase_rejected(self):
  with self.assertRaises(TermError):ExhibitionQueue(self.root/'bad',clock=self.clock,workers=3)

 def test_disabled_status_cli(self):
  import subprocess,os
  root=Path(__file__).resolve().parents[3]
  x=subprocess.run(['python3','-B','-m','analysis.bridge_adapters','--config','config/bridge_adapters.example.json','--status'],cwd=root,capture_output=True,text=True,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},timeout=10)
  self.assertEqual(x.returncode,0,x.stderr);self.assertFalse(json.loads(x.stdout)['analysis_ready'])
 def test_status_cannot_activate_by_config(self):
  import subprocess,os
  root=Path(__file__).resolve().parents[3];cfg=json.loads((root/'config/bridge_adapters.example.json').read_text());cfg['enabled']=True
  p=self.root/'bad-config.json';p.write_text(json.dumps(cfg));p.chmod(0o600)
  x=subprocess.run(['python3','-B','-m','analysis.bridge_adapters','--config',str(p),'--status'],cwd=root,capture_output=True,text=True,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},timeout=10)
  self.assertEqual(x.returncode,2);self.assertIn('ACTIVATION_NOT_APPROVED',x.stderr)
 def test_queue_future_input_rejected(self):
  t=self.ticket();t['received_at']=(self.base+timedelta(seconds=3)).isoformat()
  with self.assertRaisesRegex(TermError,'FUTURE_INPUT'):self.queue.enqueue(t)


 def test_authenticated_new_event_supersedes_old_job(self):
  self.queue.enqueue(self.ticket())
  def calculate(_):raise TermError('INPUT_EVENT_SUPERSEDED')
  self.assertEqual(self.queue.run(calculate)['jobs'][0]['status'],'superseded')

 def test_signed_link_failure_stops_following(self):
  for n in range(1,4):self.queue.enqueue(self.ticket(n))
  def fail(_):raise TermError('LINK_LATEST_FAILED')
  result=self.queue.run(fail);self.assertLessEqual(len(result['jobs']),2)
  self.assertTrue(any(x['global_hold']for x in result['jobs']));self.assertTrue(all(x['status']=='held'for x in result['jobs']))
  with self.assertRaisesRegex(TermError,'GLOBAL_HOLD_NO_RETRY'):self.queue.run(fail)

if __name__=='__main__':unittest.main()
