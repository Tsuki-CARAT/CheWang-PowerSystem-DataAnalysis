"""No broker writes. Exercise nested data folders, selection, pacing and delivery error handling."""
import contextlib,io,unittest,tempfile,csv,json,sys,os,runpy
from pathlib import Path
from unittest.mock import patch
import confluent_kafka as ck
from verify import GEN,BASE
class Fake:
    fail=False
    def __init__(self,config):self.msgs=[];Fake.current=self
    def produce(self,topic,key,value,on_delivery):
        self.msgs.append((key.decode(),json.loads(value)))
        on_delivery('test failure' if self.fail else None,None)
    def flush(self,timeout):return 0
    def poll(self,delay):pass
class Unit(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        r=Path(self.tmp.name)
        (r/'dim').mkdir()
        for name in ['grid_pile_profile','sh_grid_500m']:
            (r/f'dim/{name}.csv').write_text('grid_id\n1_2\n')
        folder=r/'ods/vehicle/dt=20260907/dt=20260907'
        folder.mkdir(parents=True)
        (folder/'vehicle_15min.csv').write_text('start_time_15min,grid_id,vehicle_type,num_vehicle,num_vehicle_d,num_vehicle_p,num_vehicle_c,avg_soc\n'
            '2026-09-07 17:00,1_2,A,4,1,0,1,40\n2026-09-07 17:00,1_2,A,4,1,0,1,40\n'
            '2026-09-07 17:00,1_2,B,6,0,0,2,80\n2026-09-07 17:00,bad,B,2,0,0,0,5\n')
    def invoke(self,*args):
        with patch.object(ck,'Producer',Fake),patch.object(sys,'argv',[str(GEN),'--data',self.tmp.name,'--only','vehicle','--slots','69',*args]),contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
            runpy.run_path(str(GEN),run_name='__main__')
        return Fake.current.msgs
    def test_aggregate(self):
        msgs=self.invoke('--all-grids','--rate','0')
        self.assertEqual(len(msgs),90)
        self.assertEqual(msgs[0][0],'1_2')
        self.assertEqual(msgs[-1][1]['event_ts'],BASE+890000)
        self.assertAlmostEqual(sum(m['num_vehicle'] for _,m in msgs),10)
        self.assertAlmostEqual(sum(m['num_vehicle_c'] for _,m in msgs),3)
        self.assertAlmostEqual(msgs[0][1]['avg_soc'],64)
    def test_pacing(self):
        with patch('time.sleep') as sleep,patch('time.monotonic',return_value=0):
            msgs=self.invoke('--realtime','--interval','300','--rate','1')
            self.assertEqual(len(msgs),3)
            self.assertEqual([c.args[0] for c in sleep.call_args_list],[300,600,900])
    def test_failed_ack(self):
        with patch.object(Fake,'fail',True),self.assertRaises(RuntimeError):self.invoke()
    def test_invalid(self):
        for opts in [('--interval','0'),('--interval','7'),('--slots','97'),('--slots','70-69')]:
            with self.assertRaises((ValueError,SystemExit)):self.invoke(*opts)
if __name__=='__main__':unittest.main()
