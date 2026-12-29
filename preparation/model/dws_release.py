"""Immutable DWS release identity shared by the GPU worker and dashboard API."""
from pathlib import Path
from functools import lru_cache
import hashlib
import json

HERE = Path(__file__).resolve().parent
ROOT = HERE / "runs/p4-dws-v5/validated"
DATA = HERE / "runs/dws-h1"
MODEL = "cpw-swin-v5"
MANIFEST_SHA = "63dc369943ed2ba5e04f98a44f6cefbd212656c2242d3271fe9fc9c0e8263cad"
WEIGHT_SHA = "9a4d05f17139429e7f86bf4934c2e89dcebaaed76d779c61a4094af28028501d"
DATASET_SHA = "e89ecdfc746a838a2cbfeda47face943305427aa10cb8984a35d11da9496f048"
RELEASE = "cpw-dws-v5-20260907-" + MANIFEST_SHA[:12]
DATASET = "cpw-dws-82-" + DATASET_SHA[:12]
SCHEMA = "cpw-dws-inference-v1"


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(4 << 20), b""):
            h.update(b)
    return h.hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def signature(paths):
    return tuple((str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in paths)


@lru_cache(maxsize=1)
def _report(key):
    require(sha(ROOT/"stage_manifest.json") == MANIFEST_SHA, "Release manifest mismatch")
    manifest = read(ROOT/"stage_manifest.json")
    require(sha(ROOT/"metrics.json") == manifest["files"]["metrics.json"], "Metrics mismatch")
    r = read(ROOT/"metrics.json")
    require(r["snapshot_sha"] == DATASET_SHA and r["training"]["weight_sha"] == WEIGHT_SHA
            and r["model_version"] == MODEL and not r["placeholder"], "Release identity mismatch")
    return r


def report():
    return _report(signature([ROOT/"stage_manifest.json", ROOT/"metrics.json"]))


def metadata():
    r = report()
    return dict(release_id=RELEASE, dataset_id=DATASET, dataset_sha256=DATASET_SHA,
                release_manifest_sha256=MANIFEST_SHA, weight_sha256=WEIGHT_SHA,
                model_version=MODEL, input_schema=SCHEMA, placeholder=False,
                trained_at=r["trained_at"], evaluated_at=r["evaluated_at"])


def contract():
    r = report()
    require(sha(DATA/"manifest.json") == DATASET_SHA, "Dataset manifest mismatch")
    f = read(HERE/"feature_contract.json")
    require(sha(HERE/"feature_contract.json") == read(DATA/"manifest.json")["contracts"]["feature_contract.json"],
            "Feature schema mismatch")
    return dict(**metadata(), source=r["source"], channels=sum((f["groups"][g] for g in
                ("power","pile","vehicle")), []), feature_count=82,
                input_time_idx=[575,670], target_time_idx=[576,671], replay_date="2026-09-07",
                slot_semantics="slot 1 starts at 00:00; inference slot is the last completed input; alerts slot is input slot on replay date, 0 is previous-day slot96",
                horizon=1, warning_leads=[1,2,3,4], overload_threshold=.9, queue_default=.8,
                risk_mapping=dict(overload="critical", queue="warning", normal="normal", missing=None),
                watch="reserved, never fabricated", interval=r["error_band"],
                missing_policy="JSON null preserves missing channels; dirty=true masks the complete grid row; observed zero remains zero",
                context_policy="unsubmitted grids use same-time frozen DWS input; prior-day statistics and Sep4 recursive covariates are frozen; only the course replay range is supported")
