import sys,subprocess as sp, os, time, json, socket, shutil, contextlib
from pathlib import Path
from urllib.request import build_opener, ProxyHandler, Request


ROOT=Path(__file__).resolve().parents[1]
WEB=ROOT/'preparation/dashboard/web'
API=ROOT/'implementation/history-api'
AGENT=ROOT/'preparation/agent'
LOG=WEB/'.runtime/18.6'
HTTP=build_opener(ProxyHandler({}))

def request(port,path,body=None):
    url=f"http://127.0.0.1:{port}/api/v1/{path}"
    req=Request(url,data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json'})
    with HTTP.open(req,timeout=16) as r:
        return json.load(r)

def busy(port):
    with socket.socket() as s:
        s.settimeout(.4)
        return s.connect_ex(('127.0.0.1',port))==0

def env_for(root,demo):
    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',PYTHONUTF8='1',
             CPW_MYSQL_CA=str(root/'implementation/history-api/.runtime/mysql-ca.pem'),
             CPW_PASSWORD_FILE=str(root/'implementation/data-platform/secrets/app.txt'),
             CPW_READER_FILE=str(root/'implementation/data-platform/secrets/p2-reader.txt'),
             CPW_REALTIME_DB='cpw_demo' if demo else 'cpw_app',
             CPW_REALTIME_DB_USER='cpw_demo_user',
             CPW_REALTIME_PASSWORD_FILE=str(root/'implementation/data-platform/secrets/demo.txt'),
             CPW_AGENT_STREAM='continuous_demo' if demo else 'ods_replay')
    for k in ['CPW_MYSQL_CA','CPW_PASSWORD_FILE']+(['CPW_REALTIME_PASSWORD_FILE'] if demo else []):
        if not Path(env[k]).is_file():raise RuntimeError(f'缺少本机配置 {k}')
    return env

@contextlib.contextmanager
def stack(mode,config=ROOT,testing=False,web=True):
    demo=mode!='formal'
    port=18460 + (10 if demo else 0)
    agent,ui=port+1,port+2
    if any(busy(p) for p in (port,agent,ui)):
        raise RuntimeError(f"端口 {port}–{ui} 已被占用，未终止其他进程")
    LOG.mkdir(exist_ok=True,parents=True)
    env=env_for(config,demo)
    env.update(CPW_GATEWAY_PORT=str(port),CPW_API=f'http://127.0.0.1:{port}',CPW_STREAM=f'http://127.0.0.1:{port}',
               CPW_MODEL=f'http://127.0.0.1:{port}',CPW_AGENT=f'http://127.0.0.1:{agent}',CPW_PREVIEW='0')
    if testing:
        env['CPW_LOCAL_VERIFY']='1'
        env.pop("DEEPSEEK_API_KEY",None)
    children=[]
    def launch(name,cwd,cmd,p):
        log=LOG/f'{mode}-{name}.log'
        with log.open('wb') as f:
            proc=sp.Popen(cmd,cwd=cwd,env=env,stdin=sp.DEVNULL,stdout=f,stderr=sp.STDOUT,creationflags=sp.CREATE_NO_WINDOW)
        children.append(proc)
        for _ in range(160):
            if proc.poll() is not None:break
            if busy(p):return
            time.sleep(.2)
        raise RuntimeError(f'{name} 启动失败，请查看 {log}')
    try:
        for name,where,module,p in [('api',API,'app',port),('agent',AGENT,'cpw_agent_api',agent)]:
            launch(name,where,[sys.executable,'-B','-m','uvicorn',module+':app','--host','127.0.0.1','--port',str(p)],p)
        runtime=request(port,'runtime')
        if Path(runtime['source_root'])!=ROOT:raise RuntimeError('API 工作树不匹配')
        if web:launch('web',WEB,[shutil.which('node'),'node_modules/vite/bin/vite.js','--host','127.0.0.1','--strictPort','--port',str(ui)],ui)
        yield port,agent,ui
    finally:
        for proc in reversed(children):
            if proc.poll() is None:
                # Only the child created here. A Windows venv launcher has a Python child.
                sp.run(['taskkill','/PID',str(proc.pid),'/T','/F'],capture_output=True,creationflags=sp.CREATE_NO_WINDOW)
                proc.wait(timeout=10)



def sampling(mode):
    if mode not in ("fast","complete"):
        raise ValueError("请选择 fast 或 complete")
    return (900,5) if mode=="fast" else (10,0)


def check_source(current,mode):
    expected="ods_replay" if mode=="formal" else "continuous_demo"
    if current["meta"]["source_mode"]!=expected:
        raise RuntimeError("实时来源与所选模式不符，已停止启动")
    if mode=="formal":
        return
    ingest=current["data"].get("demo",{}).get("ingest") or {}
    interval,seconds=sampling(mode)
    if (ingest.get("sample_interval"),ingest.get("target_seconds"))!=(interval,seconds):
        raise RuntimeError("当前采样频率与所选模式不一致。请在启动联动版中选择所需速度并确认切换。")


def demo_start(mode,config):
    from switch_demo import switch
    return switch(mode,config,env_for(config,True))


def stop_owned(job):
    if job:
        import realtime_demo as demo
        if demo.load_state().get("job_id")!=job:
            raise RuntimeError("作业归属已变化，拒绝停止")
        sp.run([sys.executable,'-B',str(ROOT/'tools/realtime_demo.py'),'stop','--owner-job',job],
               cwd=ROOT,check=True)


def await_source(api,mode,job=None,check=False):
    import realtime_demo as demo
    limit=480 if mode=="complete" else 120
    end=time.monotonic()+limit
    next_notice=0
    next_health=0
    state=demo.load_state() if mode!="formal" else {}
    start=state.get("start_sequence",-1) if job or state.get("phase")=="running" else -1
    while True:
        current=request(api,"realtime/current")
        data=current["data"]
        info=data.get("demo") or {}
        ingest=info.get("ingest") or {}
        try:
            check_source(current,mode)
            if mode=="formal" or check or (info.get("sequence_no",-1)>start and
                                            current["meta"]["status"]=="running"):
                return current
        except RuntimeError:
            if check or mode=="formal":
                raise
        now=time.monotonic()
        if now>end:
            raise RuntimeError("等待新模式首个完整窗口超时，请检查 producer.log 与 Flink。")
        if now>=next_health and job:
            if not any(j["jid"]==job for j in demo.demo_jobs()) or not demo.alive(state.get("producer")):
                raise RuntimeError("回放已停止，请检查隔离生产者日志和 Flink。")
            next_health=now+25
        if now>=next_notice:
            if (ingest.get("sample_interval"),ingest.get("target_seconds"))==sampling(mode):
                print("等待新窗口提交，当前采集 slot{}，已消费 {:,} / {:,} 条（{}%）".format(
                    ingest.get("source_slot"),ingest.get("received_records",0),ingest.get("expected_records",0),
                    ingest.get("percent",0)),flush=True)
            else:
                print("等待隔离生产者切换采样频率，上一窗数值暂时保留。",flush=True)
            next_notice=now+10
        time.sleep(1)


def report(api,ui,mode,job=None,check=False):
    url=f"http://127.0.0.1:{ui}/"+("realtime" if mode!="formal" else "")
    print("大屏地址",url,flush=True)
    data=await_source(api,mode,job,check)
    print(mode,data['meta']['source_mode'],data["meta"]["status"],
          "最新完整窗口", data["data"].get("slot"),flush=True)
    for model in ("v5","full82"):
        result=request(api,"forecast/metrics?model="+model)
        if result["meta"]["model_version"]!={"v5":"cpw-swin-v5","full82":"cpw-swin-full82-v1"}[model]:
            raise RuntimeError("预测接口版本不匹配")


def existing_demo():
    ports=(18470,18471,18472)
    if not all(busy(p) for p in ports):
        return False
    if Path(request(18470,"runtime")["source_root"]).resolve()!=ROOT:
        return False
    if Path(request(18472,"runtime")["source_root"]).resolve()!=ROOT:
        return False
    return True


@contextlib.contextmanager
def services(mode,config,check):
    if mode!="formal" and existing_demo():
        print("已找到本副本的联动服务，复用现有端口。",flush=True)
        yield 18470,18471,18472,True
    else:
        with stack(mode,config,testing=check) as (api,agent,ui):
            yield api,agent,ui,False


def interactive(mode,config,check=False):
    from switch_demo import Cancelled
    prior=None
    with services(mode,config,check) as (api,agent,ui,attached):
        job=None
        try:
            while True:
                if mode!="formal" and not check:
                    try:
                        created=demo_start(mode,config)
                        if created:job=created
                    except Cancelled as exc:
                        print(str(exc),flush=True)
                        if not prior:return
                        mode=prior
                report(api,ui,mode,job,check)
                if check:return
                if attached:
                    print("已接入后台联动服务，可关闭此窗口。访问 http://127.0.0.1:18472/realtime",flush=True)
                    return
                prior=mode
                if mode=="formal":
                    input("保持本窗口打开。按回车结束本次启动的正式查询服务。")
                    return
                print("回车退出时"+("停止本次创建的隔离回放。" if job else "保留接入的已有回放。"),flush=True)
                key=input("切换速度请输入 2（五秒）或 3（完整），直接回车退出 > ").strip()
                if not key:return
                mode={"2":"fast","3":"complete"}.get(key,mode)
        finally:
            if job and not attached:
                import realtime_demo as demo
                if demo.load_state().get("job_id")==job:
                    stop_owned(job)


def hosted(config):
    """Keep the local dashboard available after unattended acceptance."""
    import realtime_demo as demo
    with stack("complete",config) as (api,agent,ui):
        marker=LOG/"demo-host.json"
        stop=LOG/"stop-host"
        token=str(os.getpid())+"-"+str(time.time_ns())
        marker.write_text(json.dumps({"token":token}),encoding="utf8")
        try:
            print("联动服务 http://127.0.0.1:18472/realtime",flush=True)
            while not stop.exists() or stop.read_text(encoding="utf8")!=token:
                time.sleep(1)
            s=demo.load_state()
            if s.get("phase")=="running" and any(j["jid"]==s.get("job_id") for j in demo.demo_jobs()):
                stop_owned(s["job_id"])
        finally:
            if marker.exists() and json.loads(marker.read_text(encoding="utf8"))["token"]==token:
                marker.unlink()


def main():
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=["formal","fast","complete","host","stop"],nargs="?")
    parser.add_argument("--check",action="store_true",help="仅验证运行中的数据源，不更改作业")
    args=parser.parse_args()
    config=Path(os.getenv("CPW_INTEGRATION_CONFIG",str(ROOT))).resolve()
    mode=args.mode
    if mode is None:
        mode={"1":"formal","2":"fast","3":"complete","0":"stop"}.get(
            input("1 正式回放    2 五秒演示    3 完整采样    0 关闭后台联动演示\n请选择 1 / 2 / 3 / 0 > ").strip())
    if not mode:raise SystemExit("未选择有效模式。")
    if mode=="host":
        return hosted(config)
    if mode=="stop":
        marker=LOG/"demo-host.json"
        if not marker.exists() or not existing_demo():
            raise SystemExit("未找到本副本的后台服务。前台运行时请在原窗口按回车退出。")
        if input("停止本副本后台联动服务及其隔离回放？[y/N] ").strip().lower() in ("y","yes","是","确认"):
            (LOG/"stop-host").write_text(json.loads(marker.read_text(encoding="utf8"))["token"],encoding="utf8")
            for _ in range(90):
                if not busy(18470):
                    print("后台联动服务已退出。")
                    return
                time.sleep(1)
            raise RuntimeError("请核查后台联动服务日志。")
        return
    interactive(mode,config,args.check)


if __name__=="__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("已退出。")
    except (RuntimeError,sp.CalledProcessError,OSError,KeyError,ValueError) as exc:
        raise SystemExit("联动启动未完成。"+str(exc)) from None
