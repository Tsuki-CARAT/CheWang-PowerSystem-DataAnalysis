"""P4 operator state. Opt-in, separate from forecast releases and P3 MySQL."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter(prefix="/api/v1/forecast", tags=["预测规则与确认"])
PROFILE = os.environ.get("CPW_P4_PROFILE", "")
if PROFILE not in ("", "demo", "test"):
    raise RuntimeError("无效的 P4 配置")
DB = Path(__file__).parent / ".runtime" / ("p4-" + PROFILE + ".sqlite3")


@contextmanager
def transaction(write=False):
    try:
        with closing(sqlite3.connect(DB, timeout=4)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn
    except sqlite3.Error as exc:
        raise HTTPException(503, "预测配置存储不可用，未回退到其他规则") from exc


def initialize():
    if not PROFILE:
        return
    DB.parent.mkdir(parents=True, exist_ok=True)
    with transaction(True) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS policy (
            id INTEGER PRIMARY KEY CHECK(id=1),
            percent INTEGER NOT NULL CHECK(percent BETWEEN 1 AND 100),
            revision INTEGER NOT NULL)""")
        db.execute("INSERT OR IGNORE INTO policy VALUES(1,80,1)")
        db.execute("""CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY, at TEXT NOT NULL, operator TEXT NOT NULL,
            action TEXT NOT NULL, revision INTEGER NOT NULL,
            previous TEXT NOT NULL, current TEXT NOT NULL,
            model TEXT, release_id TEXT, day TEXT, origin INTEGER,
            target INTEGER, grid TEXT, risk TEXT)""")
        db.execute("""CREATE INDEX IF NOT EXISTS by_alert ON events
            (revision,release_id,day,origin,target,grid,id)""")


def state(db):
    row = db.execute("SELECT percent,revision FROM policy WHERE id=1").fetchone()
    if not row:
        raise HTTPException(503, "缺少预测规则")
    return dict(official_queue=row["percent"]/100, revision=row["revision"])


def resolve(mode, queue):
    cfg = dict(official_queue=.8, revision=0)
    if PROFILE:
        with transaction() as db:
            cfg = state(db)
    active = cfg["official_queue"]
    if mode == "official" and queue is not None and queue != active:
        raise HTTPException(422, "正式排队阈值已限定，请刷新或使用试算")
    return (active if queue is None else queue), cfg


def annotate(items, release, day, slot, revision):
    if not revision:
        return
    with transaction() as db:
        if state(db)["revision"] != revision:
            raise HTTPException(409, "规则已更新，请刷新")
        latest = {(e["grid"], e["target"]): e for e in db.execute(
            """SELECT grid,target,id,operator,at,current FROM events
               WHERE revision=? AND release_id=? AND day=? AND origin=? ORDER BY id""",
            (revision, release, day, slot))}
    for item in items:
        event = latest.get((item["grid_id"], item["slot"]))
        if event:
            item["confirmation"] = dict(version=event["id"], operator=event["operator"],
                                        at=event["at"], read=event["current"] == "read")


def local(request: Request):
    if not PROFILE:
        raise HTTPException(404, "未启用 P4 操作")
    host = request.headers.get("host")
    origins = {"http://127.0.0.1:18672", "http://localhost:18672"}
    if (request.client is None or request.client.host not in ("127.0.0.1", "::1")
            or host not in {"127.0.0.1:18670","localhost:18670","127.0.0.1:18672","localhost:18672"}
            or request.headers.get("origin") not in origins):
        raise HTTPException(403, "仅本机 P4 页面允许操作")
    if request.headers.get("content-type","").split(";")[0].lower() != "application/json":
        raise HTTPException(415, "仅接受 JSON")


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    operator: str = Field(pattern=r"^[A-Za-z0-9_.一-龥-]{1,32}$")
    revision: int = Field(ge=1, le=2**53-1)


class Rule(Edit):
    percent: int = Field(ge=1, le=100)


class Confirm(Edit):
    model: Literal["v5","full82"]
    release_id: str = Field(min_length=1, max_length=120)
    day: str
    origin: int = Field(ge=0, le=95)
    target: int = Field(ge=1, le=96)
    grid: str = Field(pattern=r"^\d{1,4}_\d{1,4}$")
    version: int = Field(ge=0, le=2**53-1)
    read: bool


def guard(db, revision):
    cfg = state(db)
    if revision != cfg["revision"]:
        raise HTTPException(409, "规则已更新，请刷新")
    return cfg


def log(db, body, action, revision, previous, current, risk=None):
    alert = isinstance(body, Confirm)
    fields = (body.model, body.release_id, body.day, body.origin, body.target, body.grid, risk) if alert else (None,)*7
    at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    cursor = db.execute("""INSERT INTO events
        (at,operator,action,revision,previous,current,model,release_id,day,origin,target,grid,risk)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (at, body.operator, action, revision, previous, current, *fields))
    return dict(version=cursor.lastrowid, at=at, operator=body.operator)


@router.patch("/policy", dependencies=[Depends(local)])
def save(body: Rule):
    with transaction(True) as db:
        cfg = guard(db, body.revision)
        previous = round(cfg["official_queue"]*100)
        if previous != body.percent:
            db.execute("UPDATE policy SET percent=?,revision=revision+1 WHERE id=1", (body.percent,))
            log(db, body, "threshold", body.revision+1, f"{previous}%", f"{body.percent}%")
        return dict(data=state(db))


@router.patch("/confirmations", dependencies=[Depends(local)])
def confirm(body: Confirm):
    # Recompute the actual hit on the server. Neither trial rows nor caller-supplied risk are trusted.
    import forecast
    import outlook
    if body.day != forecast.DAY or not 1 <= body.target-body.origin <= 4:
        raise HTTPException(422, "无效的回放日或目标时段")
    with transaction() as db:
        cfg = guard(db, body.revision)
    result = outlook.outlook(body.grid, Response(), slot=body.origin, dt=body.day,
                             model=body.model, mode="official", queue=cfg["official_queue"],
                             overload=.9, release_id=body.release_id)
    point = result["data"]["points"][body.target-body.origin-1]
    if point["slot"] != body.target or point["level"] not in ("queue","overload"):
        raise HTTPException(422, "该网格时段没有命中正式预警")
    risk = "both" if point["overload"] and point["queue"] else point["level"]
    with transaction(True) as db:
        guard(db, body.revision)
        last = db.execute("""SELECT id,current FROM events WHERE revision=? AND release_id=?
            AND day=? AND origin=? AND target=? AND grid=? ORDER BY id DESC LIMIT 1""",
            (body.revision, body.release_id, body.day, body.origin, body.target, body.grid)).fetchone()
        previous = last["current"] if last else "unread"
        current = "read" if body.read else "unread"
        if body.version != (last["id"] if last else 0) or previous == current:
            raise HTTPException(409, "确认状态已变化，请刷新")
        entry = log(db, body, "confirm" if body.read else "reopen", body.revision, previous, current, risk)
        return dict(data=dict(**entry, read=body.read))


@router.get("/audit")
def history(response: Response, before: int = Query(ge=1, le=2**63-1, default=2**63-1)):
    if not PROFILE:
        raise HTTPException(404, "未启用 P4 操作")
    response.headers["Cache-Control"] = "no-store"
    with transaction() as db:
        rows = db.execute("SELECT * FROM events WHERE id<? ORDER BY id DESC LIMIT 21", (before,)).fetchall()
        return dict(data=dict(**state(db), items=[dict(r) for r in rows[:20]], more=len(rows)>20))
