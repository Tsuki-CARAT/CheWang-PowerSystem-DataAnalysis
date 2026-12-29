"""Integration test for the CPW local replay only. Keep the broker restart in finally."""
import json,time,sys,subprocess,csv,urllib.request
from pathlib import Path
from control import BOOT,STREAMS,push,Producer
from confluent_kafka import Consumer,TopicPartition
D=Path(__file__).resolve().parent
root=D.parents[2]
def query(s):
    p=subprocess.run(['docker','exec','-i','cpw-mysql','sh','-c','MYSQL_PWD=$(cat /run/secrets/cpw_app_password) mysql -ucpw_app_user --default-character-set=utf8mb4 -Dcpw_app -N -B'],input=s.encode(),capture_output=True,timeout=40)
    if p.returncode:raise RuntimeError(p.stderr.decode('utf8','replace'))
    return p.stdout.decode('utf8').strip()
def status():
    return query("select freshness,last_update,event_ts,late_events,(select count(*) from rt_window),(select count(*) from rt_grid_15min),(select max(last_update) from rt_grid_15min) from rt_status").split('\t')
def until(fn,timeout=90):
    start=time.monotonic()
    while time.monotonic()-start<timeout:
        x=fn()
        if x:return x
        time.sleep(1)
    raise TimeoutError(str(fn))
def piece(slot):
    with (root/'01-数据/ods/power/dt=20260907/power_15min.csv').open(encoding='utf-8-sig') as f:
        r=next(r for r in csv.DictReader(f) if int(r['slot'])==slot and r['grid_id']=='100_119')
    data={'grid_id':r['grid_id'],'event_ts':1788771600000+(slot-69)*900000,'source_mode':'ods_replay'}
    data.update({k:float(r[k]) for k in ('charge_load','station_load','pv_gen')})
    p=Producer({'bootstrap.servers':BOOT,'partitioner':'murmur2_random','enable.idempotence':True})
    errors=[]
    for _ in range(2):p.produce('cpw-power',key=r['grid_id'],value=json.dumps(data),on_delivery=lambda e,m:errors.append(str(e)) if e else None)
    if p.flush(30) or errors:raise ValueError(errors)
def record(label):
    state=status()
    print(label,state,flush=True)
    out[label]=state
    (D/'outage.json').write_text(json.dumps(out,indent=2),encoding='utf8')
    return state
def kafka():
    return subprocess.check_output(['docker','inspect','--format={{.State.Health.Status}}','cpw-kafka'],text=True).strip()
if __name__=='__main__':
    out={}
    assert kafka()=='healthy'
    assert status()[4]=='1'
    piece(70)
    until(lambda:status()[0]=='running',25)
    before=record('running')
    try:
        subprocess.run(['docker','stop','-t','15','cpw-kafka'],check=True,timeout=35)
        time.sleep(10)
        after=record('stopped_10s')
        assert after[0]=='stale' and after[1:]==before[1:],(before,after)
    finally:
        subprocess.run(['docker','start','cpw-kafka'],check=True,timeout=45)
    until(lambda:kafka()=='healthy',120)
    print('broker restored',flush=True)
    subprocess.run([sys.executable,'-X','utf8','-u',str(root/'realtime/gen_10s_stream.py'),'--dt','20260907','--slots','70','--interval','10','--only','all','--pile-include-zero','--rate','0','--bootstrap',BOOT],check=True,timeout=450)
    until(lambda:status()[0]=='running',35)
    record('resumed')
    push(70,29000)
    time.sleep(12)
    assert record('at_29s')[4]=='1'
    push(70,31000)
    until(lambda:status()[4]=='2',100)
    done=record('at_31s')
    time.sleep(3)
    piece(69)
    until(lambda:int(status()[3])>=int(done[3])+2,35)
    late=record('late_rejected')
    assert done[4:]==late[4:] and done[5]=='10000'
