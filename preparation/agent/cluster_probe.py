"""Read-only readiness checks for the local Hive/HBase Docker platform.

The probe never starts containers, reads secrets, or treats an image as a
running data source. It is safe to expose in the agent health endpoint.
"""
from __future__ import annotations

import os
import socket
import subprocess
import time
from threading import Lock
from dataclasses import dataclass, asdict


@dataclass(frozen=True)
class Endpoint:
    name: str
    container: str
    host: str
    port: int


ENDPOINTS = (
    Endpoint("hive_server2", "cpw-hiveserver2", "127.0.0.1", int(os.getenv("CPW_HIVE_PORT", "11000"))),
    Endpoint("hbase_master", "cpw-hmaster", "127.0.0.1", 16010),
    Endpoint("hbase_region", "cpw-region", "127.0.0.1", 16030),
    # REST is the bounded business client endpoint used by the Agent.  The
    # Master and RegionServer ports above are management ports only.
    Endpoint("hbase_rest", "cpw-hbase-rest", "127.0.0.1", int(os.getenv("CPW_HBASE_REST_PORT", "18080"))),
)

_HIVE_CHECK = {"at": 0.0, "result": {"ready": False}}
_HIVE_LOCK = Lock()


def _hive_data(reachable):
    if not reachable:
        _HIVE_CHECK.update(at=0.0, result={"ready": False})
        return {"ready": False}
    with _HIVE_LOCK:
        if time.monotonic() - _HIVE_CHECK["at"] > 15:
            try:
                from .hive_engine import readiness
            except ImportError:
                from hive_engine import readiness
            _HIVE_CHECK.update(at=time.monotonic(), result=readiness())
        return _HIVE_CHECK["result"]


def _tcp(host: str, port: int, timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _containers() -> dict[str, str]:
    try:
        p = subprocess.run(
            ["docker", "ps", "-a", "--format", "{{.Names}}\\t{{.Status}}"],
            capture_output=True, text=True, encoding="utf-8", timeout=2, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    result = {}
    for line in p.stdout.splitlines():
        name, sep, status = line.partition("\t")
        if sep and name:
            result[name] = status
    return result


def probe() -> dict:
    containers = _containers()
    items = []
    for endpoint in ENDPOINTS:
        status = containers.get(endpoint.container, "missing")
        items.append({
            **asdict(endpoint),
            "container_status": status,
            "container_running": status.startswith("Up "),
            "tcp_reachable": _tcp(endpoint.host, endpoint.port),
        })
    hive = next(x for x in items if x["name"] == "hive_server2")
    hbase = [x for x in items if x["name"].startswith("hbase_")]
    hbase_services = [x for x in hbase if x["name"] in {"hbase_master", "hbase_region"}]
    hbase_rest = next(x for x in hbase if x["name"] == "hbase_rest")
    hive_ready = hive["container_running"] and hive["tcp_reachable"]
    business = _hive_data(hive_ready)
    return {
        "configured": True,
        "hive": {"ready": hive_ready,
                 "data_ready": business["ready"], "business": business,
                 "endpoint": hive},
        "hbase": {"ready": all(x["container_running"] and x["tcp_reachable"] for x in hbase_services)
                  and hbase_rest["container_running"] and hbase_rest["tcp_reachable"],
                  "endpoints": hbase},
        "containers_seen": len(containers),
        "note": "镜像存在不等于容器运行，ready 只在容器状态和端口均通过时为 true",
    }


if __name__ == "__main__":
    import json
    print(json.dumps(probe(), ensure_ascii=False, indent=2))
