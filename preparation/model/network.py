"""Feature-fusion Swin/MoE forecaster for the 82-channel CPW contract.

The course source provides one aligned feature vector per grid/slot. Channels
are therefore the tokens in this implementation. A temporal-window encoder
requires historical feature windows from the production DWS adapter, which are
not present in the supplied NPZ files.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import math

import torch
from torch import nn
import torch.nn.functional as F


@dataclass
class ModelConfig:
    feature_count: int = 82
    embed_dim: int = 512
    heads: int = 4
    window_size: int = 8
    depth: int = 24
    decoder_dim: int = 128
    experts: int = 4
    top_k: int = 2
    moe_layers: tuple[int, ...] = (4, 10, 16, 22)
    dropout: float = 0.0

    def validate(self) -> None:
        if self.embed_dim % self.heads:
            raise ValueError("embed_dim must be divisible by heads")
        if not 1 <= self.top_k <= self.experts:
            raise ValueError("top_k must be between 1 and experts")
        if any(i < 0 or i >= self.depth for i in self.moe_layers):
            raise ValueError("moe_layers must refer to existing blocks")


class WindowAttention(nn.Module):
    def __init__(self, dim: int, heads: int, window: int, shift: bool, dropout: float):
        super().__init__()
        self.window, self.shift = window, shift
        self.attn = nn.MultiheadAttention(dim, heads, dropout=dropout, batch_first=True)
        self.proj = nn.Linear(dim, dim)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        b, n, d = x.shape
        pad = (-n) % self.window
        if pad:
            x = F.pad(x, (0, 0, 0, pad), mode="replicate")
        n_pad = x.shape[1]
        shift = self.window // 2 if self.shift else 0
        if shift:
            x = torch.roll(x, shifts=-shift, dims=1)
        x = x.reshape(b, n_pad // self.window, self.window, d).reshape(-1, self.window, d)
        y, _ = self.attn(x, x, x, need_weights=False)
        y = y.reshape(b, n_pad // self.window, self.window, d).reshape(b, n_pad, d)
        if shift:
            y = torch.roll(y, shifts=shift, dims=1)
        return self.proj(y[:, :n, :])


class TopKMoE(nn.Module):
    def __init__(self, dim: int, experts: int, top_k: int, dropout: float):
        super().__init__()
        self.experts, self.top_k = experts, top_k
        self.router = nn.Linear(dim, experts)
        self.ffns = nn.ModuleList([
            nn.Sequential(nn.Linear(dim, dim * 4), nn.GELU(), nn.Dropout(dropout), nn.Linear(dim * 4, dim))
            for _ in range(experts)
        ])

    def forward(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        logits = self.router(x)
        probs = logits.softmax(dim=-1)
        weights, indices = probs.topk(self.top_k, dim=-1)
        weights = weights / weights.sum(dim=-1, keepdim=True).clamp_min(1e-9)
        out = torch.zeros_like(x)
        for expert_id, expert in enumerate(self.ffns):
            selected = indices.eq(expert_id)
            token_mask = selected.any(dim=-1)
            if token_mask.any():
                expert_out = expert(x[token_mask])
                picked_weights = (weights * selected.to(weights.dtype)).sum(dim=-1)[token_mask].unsqueeze(-1)
                out[token_mask] += expert_out * picked_weights
        # Switch-style importance/load term discourages routing collapse.
        importance = probs.mean(dim=(0, 1))
        load = F.one_hot(indices, self.experts).float().mean(dim=(0, 1, 2))
        aux = self.experts * torch.sum(importance * load)
        return out, aux


class SwinBlock(nn.Module):
    def __init__(self, config: ModelConfig, shifted: bool, use_moe: bool):
        super().__init__()
        self.norm1 = nn.LayerNorm(config.embed_dim)
        self.attn = WindowAttention(config.embed_dim, config.heads, config.window_size, shifted, config.dropout)
        self.norm2 = nn.LayerNorm(config.embed_dim)
        self.moe = TopKMoE(config.embed_dim, config.experts, config.top_k, config.dropout) if use_moe else None
        self.ffn = None if use_moe else nn.Sequential(
            nn.Linear(config.embed_dim, config.embed_dim * 4), nn.GELU(),
            nn.Dropout(config.dropout), nn.Linear(config.embed_dim * 4, config.embed_dim),
        )
        self.drop_path_prob = 0.2

    def stochastic_depth(self, x: torch.Tensor) -> torch.Tensor:
        if not self.training or self.drop_path_prob <= 0:
            return x
        keep = 1.0 - self.drop_path_prob
        shape = (x.shape[0],) + (1,) * (x.ndim - 1)
        mask = x.new_empty(shape).bernoulli_(keep)
        return x * mask / keep

    def forward(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        x = x + self.stochastic_depth(self.attn(self.norm1(x)))
        if self.moe is not None:
            z, aux = self.moe(self.norm2(x))
        else:
            z, aux = self.ffn(self.norm2(x)), x.new_zeros(())
        return x + self.stochastic_depth(z), aux


class FeatureFusionSwinMoE(nn.Module):
    """82 scalar channels -> channel tokens -> local attention/MoE -> delta kW."""
    def __init__(self, config: ModelConfig | None = None):
        super().__init__()
        self.config = config or ModelConfig()
        self.config.validate()
        d = self.config.embed_dim
        self.value_embed = nn.Linear(1, d)
        self.channel_embed = nn.Parameter(torch.empty(1, self.config.feature_count, d))
        nn.init.normal_(self.channel_embed, std=0.02)
        self.blocks = nn.ModuleList([
            SwinBlock(self.config, shifted=bool(i % 2), use_moe=i in self.config.moe_layers)
            for i in range(self.config.depth)
        ])
        self.norm = nn.LayerNorm(d)
        self.decoder = nn.Sequential(nn.Linear(d, self.config.decoder_dim), nn.GELU(), nn.Linear(self.config.decoder_dim, 1))

    def forward(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        if x.ndim != 2 or x.shape[1] != self.config.feature_count:
            raise ValueError(f"expected X [batch,{self.config.feature_count}], got {tuple(x.shape)}")
        tokens = self.value_embed(x.unsqueeze(-1)) + self.channel_embed
        aux = x.new_zeros(())
        for block in self.blocks:
            tokens, block_aux = block(tokens)
            aux = aux + block_aux
        pooled = self.norm(tokens).mean(dim=1)
        return self.decoder(pooled).squeeze(-1), aux / max(1, len(self.blocks))

    def export_config(self) -> dict:
        value = asdict(self.config)
        value["moe_layers"] = list(self.config.moe_layers)
        return value

