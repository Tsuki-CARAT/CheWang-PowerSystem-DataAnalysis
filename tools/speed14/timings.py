"""Readable per-window timings derived only from the saved run. Output is UTF-8 CSV."""
from pathlib import Path
from analyze import stamp
import csv
import sys
import json


def export(folder, out):
    def rows(name):
        return [json.loads(x) for x in (folder/name).read_text("utf-8").splitlines()]
    ui = rows("ui.jsonl")
    begin, = [i for i,v in enumerate(ui) if v["kind"]=="begin"]
    end, = [i for i,v in enumerate(ui) if v["kind"]=="end"]
    commits = {c["seq"]:c for c in rows("commits.jsonl")}
    timers = {int(s[1]):list(map(int,s[2:])) for s in
              (row.split() for row in (folder/"timers.txt").read_text("utf8").splitlines())}
    data = ui[begin+1:end]
    polls = {}
    for v in ui:
        if v["kind"]=="poll":
            polls.setdefault(v["seq"],v)
    maps = [v for v in ui if v["kind"]=="map"]
    writer = csv.writer(out,lineterminator="\n")
    writer.writerow(["序号","业务时段","绘制时间_上海","相邻绘制间隔_ms","绘制超5秒",
                     "负荷_kW","网格数","采样次数","期望记录","消费记录",
                     "启动到发完_ms","等待Kafka回执_ms","发完到触发_ms","聚合写表及发布_ms",
                     "JDBC提交调用_ms","首次实时查询_ms","邻近地图请求_ms","绘图函数_ms",
                     "双帧等待_ms","JDBC返回到绘制_有符号_ms","启动到绘制_ms"])
    last = None
    for r in data:
        if r["kind"] != "draw":
            continue
        seq = r["seq"]
        c = commits[seq]
        trigger, start, done = timers[c["logical"]]
        gap = r["epoch"]-last if last is not None else None
        last = r["epoch"]
        near = min((m for m in maps if m["slot"]==r["slot"]),
                   key=lambda m:abs(m["ms"]-last),default=None)
        writer.writerow([seq,r["slot"],stamp(last),gap,None if gap is None else int(gap>5000),
                         r["kw"],r["rows"],c["ticks"],c["expected"],c["received"],
                         c["end_send"]-c["sent_at"],c["acked"]-c["end_send"],trigger-c["end_send"],
                         start-trigger,done-start,polls.get(seq,{}).get("duration"),
                         near["duration"] if near and abs(near["ms"]-last)<2500 else None,
                         round(r["done"]-r["start"],2),round(r["paint"]-r["done"],2),
                         last-done,last-c["sent_at"]])


if __name__ == "__main__":
    export(Path(sys.argv[1]),sys.stdout)
