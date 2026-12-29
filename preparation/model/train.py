#!/usr/bin/env python3
"""Train/evaluate the horizon-1 feature-fusion Swin-MoE model.

The default architecture follows the course slides (512 embedding, 4 heads,
window 8, 24 blocks, 4 top-2 MoE blocks). Use --profile smoke for a fast local
shape/gradient test. Full training should run on a CUDA training machine.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import random
import subprocess
import sys

import numpy as np
import torch
from torch.utils.data import DataLoader, TensorDataset

from network import FeatureFusionSwinMoE, ModelConfig


def seed_everything(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def load_split(path: Path) -> dict[str, np.ndarray]:
    with np.load(path, allow_pickle=False) as z:
        out = {k: z[k] for k in z.files}
    if out["X"].ndim != 2 or out["X"].shape[1] != 82:
        raise ValueError(f"{path} has invalid X shape {out['X'].shape}, expected [N,82]")
    n = len(out["X"])
    if any(len(out[k]) != n for k in ("y", "grid_id", "date", "slot")):
        raise ValueError(f"{path} has inconsistent sample lengths")
    return out


def git_revision() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        return "unavailable"


def fit_baseline(train: dict[str, np.ndarray]) -> tuple[np.ndarray, dict[str, int], float]:
    # Dense NumPy grid×slot aggregation is quick and avoids pandas in the CUDA env.
    grid_ids, grid_index = np.unique(train["grid_id"].astype(str), return_inverse=True)
    slots = train["slot"].astype(np.int64)
    key = grid_index.astype(np.int64) * 97 + slots
    size = len(grid_ids) * 97
    sums = np.bincount(key, weights=train["y"].astype(np.float64), minlength=size)
    counts = np.bincount(key, minlength=size)
    global_mean = float(train["y"].astype(np.float64).mean())
    lookup = np.full(size, global_mean, dtype=np.float64)
    present = counts > 0
    lookup[present] = sums[present] / counts[present]
    return lookup.reshape(len(grid_ids), 97), {str(g): int(i) for i, g in enumerate(grid_ids)}, global_mean


def baseline_predict(rows: dict[str, np.ndarray], lookup: np.ndarray, grid_index: dict[str, int], global_mean: float) -> np.ndarray:
    gi = np.fromiter((grid_index.get(str(g), -1) for g in rows["grid_id"]), dtype=np.int64, count=len(rows["y"]))
    slot = rows["slot"].astype(np.int64)
    result = np.full(len(gi), global_mean, dtype=np.float32)
    valid = gi >= 0
    result[valid] = lookup[gi[valid], slot[valid]].astype(np.float32)
    return result


def metrics(y: np.ndarray, pred: np.ndarray) -> dict[str, float | int]:
    y, pred = np.asarray(y, dtype=np.float64), np.asarray(pred, dtype=np.float64)
    err = pred - y
    return {"WAPE": float(np.abs(err).sum() / max(np.abs(y).sum(), 1e-12)),
            "MAE": float(np.abs(err).mean()), "RMSE": float(np.sqrt(np.mean(err * err))), "n": int(len(y))}


@torch.inference_mode()
def predict(model: FeatureFusionSwinMoE, X: np.ndarray, mean: np.ndarray, std: np.ndarray,
            base: np.ndarray, target_std: float, device: torch.device, batch_size: int, amp: bool = False) -> np.ndarray:
    model.eval()
    preds = []
    for start in range(0, len(X), batch_size):
        xb = torch.from_numpy(X[start:start + batch_size]).to(device)
        xb = (xb - torch.as_tensor(mean, dtype=xb.dtype, device=device)) / torch.as_tensor(std, dtype=xb.dtype, device=device)
        with torch.autocast(device_type=device.type, dtype=torch.bfloat16, enabled=amp):
            delta, _ = model(xb)
        if not torch.isfinite(delta).all():
            raise FloatingPointError("model emitted non-finite forecast deltas")
        preds.append((torch.from_numpy(base[start:start + batch_size]).to(device) + delta * target_std).clamp_min(0).cpu().numpy())
    return np.concatenate(preds) if preds else np.empty(0, dtype=np.float32)


def write_predictions(path: Path, rows: dict[str, np.ndarray], pred: np.ndarray) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["grid_id", "date", "slot", "y_true", "y_pred"])
        writer.writerows(zip(rows["grid_id"].astype(str), rows["date"].astype(str),
                             rows["slot"].astype(int), rows["y"].astype(float), pred.astype(float)))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", type=Path, default=Path(__file__).parent / "artifacts")
    ap.add_argument("--output-dir", type=Path, default=Path(__file__).parent / "runs" / "fusion-swin-moe-v1")
    ap.add_argument("--profile", choices=["full", "smoke"], default="full")
    ap.add_argument("--epochs", type=int, default=100)
    ap.add_argument("--patience", type=int, default=10)
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--grad-accum", type=int, default=1)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--seed", type=int, default=20260907)
    ap.add_argument("--device", default="auto")
    ap.add_argument("--max-train-samples", type=int)
    ap.add_argument("--max-val-samples", type=int)
    ap.add_argument("--version", default="feature-fusion-swin-moe-v1")
    ap.add_argument("--amp", action=argparse.BooleanOptionalAction, default=None,
                    help="use CUDA float16 autocast (default: enabled on CUDA)")
    args = ap.parse_args()
    if args.profile == "smoke":
        args.epochs = min(args.epochs, 2)
        args.patience = 2
        args.batch_size = min(args.batch_size, 32)
        args.max_train_samples = args.max_train_samples or 2048
        args.max_val_samples = args.max_val_samples or 1024
        cfg = ModelConfig(embed_dim=64, heads=4, window_size=8, depth=2, decoder_dim=32,
                          experts=4, top_k=2, moe_layers=(1,), dropout=0.0)
    else:
        cfg = ModelConfig()
    if args.device == "auto":
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    else:
        device = torch.device(args.device)
    use_amp = device.type == "cuda" if args.amp is None else bool(args.amp and device.type == "cuda")
    if args.profile == "full" and device.type == "cpu":
        print("WARNING: full 24-block training on CPU is expected to be very slow. Use a CUDA training machine.", file=sys.stderr)
    seed_everything(args.seed)
    train = load_split(args.data_dir / "train.npz")
    val = load_split(args.data_dir / "val.npz")
    # This historical channel-token experiment is restricted to development data.
    if args.max_train_samples:
        train = {k: v[:args.max_train_samples] for k, v in train.items()}
    if args.max_val_samples:
        val = {k: v[:args.max_val_samples] for k, v in val.items()}

    # Refit only on the actual train array used by this run. No val/test values
    # participate in input or target normalization.
    mean = train["X"].astype(np.float64).mean(axis=0)
    std = np.maximum(train["X"].astype(np.float64).std(axis=0), 1e-6)
    target_std = max(float(train["y"].astype(np.float64).std()), 1e-6)
    base_train, base_val = train["X"][:, 0], val["X"][:, 0]
    lookup, grid_index, global_mean = fit_baseline(train)

    Xn = ((train["X"].astype(np.float32) - mean.astype(np.float32)) / std.astype(np.float32)).astype(np.float32)
    residual = ((train["y"].astype(np.float32) - base_train.astype(np.float32)) / target_std).astype(np.float32)
    ds = TensorDataset(torch.from_numpy(Xn), torch.from_numpy(residual))
    loader = DataLoader(ds, batch_size=args.batch_size, shuffle=True, drop_last=False, num_workers=0)
    model = FeatureFusionSwinMoE(cfg).to(device)
    optimizer = torch.optim.Adam(model.parameters(), lr=args.lr)
    # bfloat16 has a wider exponent range than float16, so no loss scaler is
    # needed and extreme MoE/router activations remain representable.
    scaler = torch.amp.GradScaler("cuda", enabled=False)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    best, best_epoch, stale = float("inf"), 0, 0
    history: list[dict] = []
    for epoch in range(1, args.epochs + 1):
        model.train()
        optimizer.zero_grad(set_to_none=True)
        train_loss_sum, count = 0.0, 0
        for batch_i, (xb, yb) in enumerate(loader, 1):
            xb, yb = xb.to(device), yb.to(device)
            with torch.autocast(device_type=device.type, dtype=torch.bfloat16, enabled=use_amp):
                delta, aux = model(xb)
                loss = torch.mean((delta.float() - yb) ** 2) + 0.01 * aux.float()
            if not torch.isfinite(loss):
                raise FloatingPointError(f"non-finite training loss at epoch {epoch}, batch {batch_i}")
            (loss / args.grad_accum).backward()
            if batch_i % args.grad_accum == 0 or batch_i == len(loader):
                optimizer.step()
                optimizer.zero_grad(set_to_none=True)
            train_loss_sum += float(loss.detach()) * len(xb)
            count += len(xb)
        val_pred = predict(model, val["X"], mean, std, base_val, target_std, device, args.batch_size, use_amp)
        val_metrics = metrics(val["y"], val_pred)
        record = {"epoch": epoch, "train_mse_delta": train_loss_sum / max(count, 1), "val": val_metrics}
        history.append(record)
        print(json.dumps(record, ensure_ascii=False))
        if val_metrics["WAPE"] < best:
            best, best_epoch, stale = float(val_metrics["WAPE"]), epoch, 0
            checkpoint = {"state_dict": model.state_dict(), "model_config": model.export_config(),
                          "model_version": args.version, "seed": args.seed, "trained_at": datetime.now(timezone.utc).isoformat(),
                          "feature_schema": "model-input-v1", "feature_count": 82, "feature_mean": mean.tolist(),
                          "feature_std": std.tolist(), "target_delta_std": target_std,
                          "input_contract": "Current-slot 82-channel features. Temporal lag windows require upstream DWS sequence adapter.",
                          "data_window": {"train": sorted(set(train["date"].astype(str))),
                                          "validation": sorted(set(val["date"].astype(str))),
                                          "test": []}, "git_revision": git_revision()}
            torch.save(checkpoint, args.output_dir / "best.pt")
        else:
            stale += 1
            if stale >= args.patience:
                break

    # Only the spatial model runs on the held-out day.
    checkpoint = torch.load(args.output_dir / "best.pt", map_location=device, weights_only=False)
    model.load_state_dict(checkpoint["state_dict"])
    val_pred = predict(model, val["X"], mean, std, base_val, target_std, device, args.batch_size, use_amp)
    val_resid = val["y"].astype(np.float64) - val_pred.astype(np.float64)
    error_band = {"method": "validation_residual_quantile_5_95", "lower_q": float(np.quantile(val_resid, 0.05)),
                  "upper_q": float(np.quantile(val_resid, 0.95))}
    metrics_doc = {"model_version": args.version, "seed": args.seed, "git_revision": git_revision(),
                   "data_window": checkpoint["data_window"], "best_epoch": best_epoch,
                   "development_only": True,
                   "grid_slot_mean": metrics(val["y"], baseline_predict(val, lookup, grid_index, global_mean)),
                   "validation": metrics(val["y"], val_pred), "error_band": error_band,
                   "placeholder": False, "device": str(device), "amp": use_amp, "profile": args.profile}
    (args.output_dir / "metrics.json").write_text(json.dumps(metrics_doc, ensure_ascii=False, indent=2), encoding="utf-8")
    (args.output_dir / "history.json").write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")
    write_predictions(args.output_dir / "validation_predictions.csv", val, val_pred)
    write_predictions(args.output_dir / "train_predictions.csv", train, baseline_predict(train, lookup, grid_index, global_mean))
    print(json.dumps(metrics_doc, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

