"""Bounded, read-only Hive and HBase adapters for stage 4."""
from __future__ import annotations
import asyncio
import base64
import json
import os
import re
import subprocess
import time
from dataclasses import dataclass
from urllib.parse import quote
import httpx
try:
    from .cluster_probe import probe
except ImportError:
    from cluster_probe import probe

class ClusterUnavailable(RuntimeError):
    pass
class ClusterEmpty(RuntimeError):
    pass
@dataclass(frozen=True)
class AdapterResult:
    rows: list[dict]
    source: str
    table: str
    query_ms: int
    locator: dict

def _safe(value: str, pattern: str) -> str:
    if not re.fullmatch(pattern, value):
        raise ValueError("集群查询参数格式无效")
    return value
async def _exec(args: list[str], stdin: str, timeout: float = 8) -> str:
    def run():
        return subprocess.run(args, input=stdin, text=True, encoding="utf-8", errors="replace", capture_output=True, timeout=timeout, check=False)
    try:
        result = await asyncio.to_thread(run)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ClusterUnavailable("集群查询超时或 Docker 客户端不可用") from exc
    if result.returncode:
        raise ClusterUnavailable("集群查询失败，已停止返回数据")
    return result.stdout

def _b64(value: str) -> str:
    return base64.b64encode(value.encode("utf-8")).decode("ascii")
def _unb64(value: str) -> str:
    try:
        return base64.b64decode(value).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return ""
def _number(value: str | None):
    if value is None or value == "": return None
    try:
        number = float(value)
        return int(number) if number.is_integer() else number
    except (TypeError, ValueError): return value
def _hbase_json(payload: dict) -> list[dict]:
    output = []
    for raw_row in payload.get("Row", []):
        row = {"row_key": _unb64(str(raw_row.get("key", "")))}
        for cell in raw_row.get("Cell", []):
            column = _unb64(str(cell.get("column", "")))
            if ":" not in column: continue
            family, name = column.split(":", 1)
            if family == "d" and re.fullmatch(r"[A-Za-z0-9_]+", name):
                row[name] = _unb64(str(cell.get("$", "")))
        output.append(row)
    return output

class HBaseAdapter:
    """HBase REST Get and bounded RowKey-range Scanner operations."""
    def __init__(self, base_url: str | None = None):
        self.base_url = (base_url or os.getenv("CPW_HBASE_REST_URL", "http://127.0.0.1:18080")).rstrip("/")
    def _ready(self):
        if not probe()["hbase"]["ready"]:
            raise ClusterUnavailable("HBase REST 业务服务未就绪")
    async def _request(self, method: str, path_or_url: str, **kwargs):
        timeout = kwargs.pop("timeout", 5.0)
        url = path_or_url if path_or_url.startswith("http") else self.base_url + path_or_url
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=timeout) as client:
                response = await client.request(method, url, **kwargs)
        except (httpx.HTTPError, OSError) as exc:
            raise ClusterUnavailable("HBase REST 查询超时或连接断开") from exc
        if response.status_code in (200, 201, 204, 404): return response
        raise ClusterUnavailable("HBase REST 查询失败，已停止返回数据")
    async def get(self, table: str, rowkey: str, columns: tuple[str, ...]) -> AdapterResult:
        self._ready()
        table = _safe(table, r"cpw:(?:street_dim|street_daily|grid_latest)")
        patterns = {"cpw:street_dim": r"\d{5}", "cpw:street_daily": r"\d{5}\|2026090[1-7]",
                    "cpw:grid_latest": r"\d+_\d+"}
        rowkey = _safe(rowkey, patterns[table])
        cols = tuple(_safe(c, r"[A-Za-z0-9_]+") for c in columns)
        started = time.perf_counter()
        response = await self._request("GET", f"/{quote(table, safe='')}/{quote(rowkey, safe='')}", headers={"Accept": "application/json"})
        if response.status_code == 404: raise ClusterEmpty("HBase 没有找到对应 RowKey")
        try: rows = _hbase_json(response.json())
        except (ValueError, json.JSONDecodeError) as exc: raise ClusterUnavailable("HBase REST 返回格式异常") from exc
        if not rows: raise ClusterEmpty("HBase 没有找到对应 RowKey")
        row = {name: _number(rows[0].get(name)) for name in cols}
        row["row_key"] = rowkey
        return AdapterResult([row], "hbase", table, round((time.perf_counter()-started)*1000), {"row_key": rowkey, "transport": "hbase-rest"})
    async def street_series(self, street_id: str, dt: str) -> AdapterResult:
        self._ready()
        sid = _safe(street_id, r"\d{5}")
        day = dt.replace("-", "")
        day = _safe(day, r"2026090[1-7]")
        prefix = f"{sid}|{day}|"
        next_day = day[:-2] + f"{int(day[-2:])+1:02d}"
        columns = "".join(f"<column>{_b64('d:' + name)}</column>"
                           for name in ("slot", "p96", "charge_load", "fault_window"))
        xml = (f'<Scanner batch="96" startRow="{_b64(prefix)}" '
               f'endRow="{_b64(f"{sid}|{next_day}|")}">{columns}</Scanner>')
        started = time.perf_counter()
        response = await self._request("POST", "/cpw%3Astreet_15min/scanner", content=xml, headers={"Content-Type":"text/xml", "Accept":"application/json"})
        location = response.headers.get("location")
        if not location: raise ClusterUnavailable("HBase REST 未返回 Scanner 地址")
        rows = []
        try:
            for _ in range(8):
                page = await self._request("GET", location, headers={"Accept":"application/json"})
                if page.status_code == 204: break
                try: rows.extend(_hbase_json(page.json()))
                except (ValueError, json.JSONDecodeError) as exc: raise ClusterUnavailable("HBase Scanner 返回格式异常") from exc
                if len(rows) > 96: raise ClusterUnavailable("HBase Scanner 超出单街道行数上限")
        finally:
            try: await self._request("DELETE", location, headers={"Accept":"application/json"})
            except ClusterUnavailable: pass
        selected = []
        for row in rows:
            if row.get("row_key", "").startswith(prefix):
                selected.append({"row_key":row["row_key"], **{name:_number(row.get(name)) for name in ("slot","p96","charge_load","fault_window")}})
        if len(selected) != 96: raise ClusterEmpty("HBase 街道分时曲线不完整")
        selected.sort(key=lambda item:int(item["slot"]))
        return AdapterResult(selected, "hbase", "cpw:street_15min", round((time.perf_counter()-started)*1000), {"row_prefix":prefix,"limit":96,"transport":"hbase-rest"})

class HiveAdapter:
    """Compatibility facade. Free-form Hive SQL is deliberately unavailable."""
    async def databases(self) -> AdapterResult:
        try:
            from .hive_engine import connection
        except ImportError:
            from hive_engine import connection
        started = time.perf_counter()
        def read():
            with connection() as conn, conn.cursor() as cur:
                cur.execute("SHOW DATABASES")
                return [{"database": r[0]} for r in cur.fetchall()]
        try:
            rows = await asyncio.to_thread(read)
        except Exception:
            raise ClusterUnavailable("HiveServer2 目录查询不可用") from None
        return AdapterResult(rows, "hive", "system.catalog", round((time.perf_counter()-started)*1000),
                             {"statement": "SHOW DATABASES", "transport": "hiveserver2-thrift"})

    async def select(self, sql: str) -> AdapterResult:
        raise ValueError("Hive 不接受自由 SQL，请使用已登记的业务工具")
