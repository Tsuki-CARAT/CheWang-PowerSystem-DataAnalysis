"""DWS-only GPU inference. Frozen training/replay modules stay unchanged."""
import os
os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
from functools import lru_cache
from threading import Lock
import numpy as np
from dws_release import HERE, ROOT, DATA, WEIGHT_SHA, DATASET_SHA, read, sha, require, report, signature

LOCK = Lock()


def paths():
    m = read(DATA/"manifest.json")
    return [DATA/"manifest.json", HERE/"runs/swin-v5/best.pt",
            HERE/"feature_contract.json", ROOT/"stage_manifest.json", ROOT/"metrics.json"] + [
        DATA/PathLike for PathLike in m["files"] if PathLike.replace("\\","/").startswith("panel/")] + [
        HERE/name for name in report()["sources"]]


@lru_cache(maxsize=1)
def loaded(key):
    require(sha(DATA/"manifest.json") == DATASET_SHA, "DWS snapshot manifest mismatch")
    m = read(DATA/"manifest.json")
    for name, digest in m["files"].items():
        if name.replace("\\","/").startswith("panel/"):
            require(sha(DATA/name) == digest, "DWS panel mismatch")
    for name, digest in report()["sources"].items():
        require(sha(HERE/name) == digest, "Frozen replay source mismatch")
    require(sha(HERE/"runs/swin-v5/best.pt") == WEIGHT_SHA, "Checkpoint mismatch")
    import torch
    torch.use_deterministic_algorithms(True)
    from p4_dws import load_service
    model, _, _ = load_service()
    return model


def model():
    return loaded(signature(paths()))


def rollout(t, grid_ids, features, dirty):
    from serve_swin5 import previous
    with LOCK:
        svc = model()
        require(all(g in svc.index for g in grid_ids), "Unknown grid")
        indices = [svc.index[g] for g in grid_ids]
        i = t + 1 - 576
        lag = previous(np.array([i]))
        updates = np.asarray(features, dtype="f")
        updates[np.asarray(dirty, dtype=bool)] = np.nan
        lag[0,indices] = updates
        missing = np.isnan(lag[0,indices]).mean(-1)
        rows = []
        for lead, (kw,cars) in enumerate(svc.steps(np.array([i]),lag,min(4,96-i)),1):
            rows.append((lead,kw[0,indices].copy(),cars[0,indices].copy()))
        return rows, indices, svc.info, missing
