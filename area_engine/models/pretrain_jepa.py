"""Deterministic self-supervised Geo-JEPA pretraining on real Indian area features.

Follows Roadmap Section 13:
- Self-supervised learning on real area features from unlabelled Indian locations.
- Needs NO house prices.
- Zero `random` module usage: uses deterministic feature-group masking.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Optional

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from area_engine.config import get_config
from area_engine.gate.lgd_lookup import load_lgd_reference
from area_engine.models.geo_jepa import FEATURE_ORDER, GeoJEPAAreaEncoder, report_to_feature_vector
from area_engine.pipeline import evaluate_location


# Deterministic feature-group masks (each hides a semantic group of features)
DETERMINISTIC_MASKS = [
    [0, 1, 2],          # Hide connectivity
    [3, 4, 5, 6],       # Hide amenities
    [7, 8, 9, 10],      # Hide built-up & satellite indices
    [11, 12, 13, 14, 15],  # Hide terrain, flood & coast
]


class JEPAPredictor(nn.Module):
    """Predicts target encoder embedding from context encoder embedding + mask indicator."""

    def __init__(self, embed_dim: int = 32, num_masks: int = len(DETERMINISTIC_MASKS)):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(embed_dim + num_masks, 64),
            nn.GELU(),
            nn.Linear(64, embed_dim),
        )

    def forward(self, z_ctx: torch.Tensor, mask_onehot: torch.Tensor) -> torch.Tensor:
        return self.net(torch.cat([z_ctx, mask_onehot], dim=-1))


def pretrain_geo_jepa_on_india(
    max_locations: Optional[int] = None,
    epochs: int = 60,
    checkpoint_path: Optional[Path | str] = None,
) -> Path:
    """Evaluate real Indian locations and pretrain GeoJEPAAreaEncoder self-supervised."""
    cfg = get_config()
    ref = load_lgd_reference(str(cfg.data_dir / "lgd_districts.json"))
    districts = ref.get("districts", [])
    if max_locations is not None:
        districts = districts[:max_locations]

    vectors = []
    masks = []
    evaluated_names = []

    for rec in districts:
        rep = evaluate_location(
            lat=rec["hq_lat"],
            lon=rec["hq_lon"],
            profile="town",
            stated_state=rec["state"],
            stated_district=rec["district"],
            config=cfg,
        )
        if rep.gate.passed:
            v, m = report_to_feature_vector(rep)
            vectors.append(v)
            masks.append(m)
            evaluated_names.append(rec["hq_name"])

    if len(vectors) < 2:
        raise RuntimeError("Need at least 2 valid Indian locations to pretrain Geo-JEPA.")

    x_raw = np.stack(vectors, axis=0)  # (N, D)
    m_all = np.stack(masks, axis=0)    # (N, D)

    # Compute deterministic mean/std over observed values only
    col_mean = np.zeros(x_raw.shape[1], dtype=np.float32)
    col_std = np.ones(x_raw.shape[1], dtype=np.float32)
    for j in range(x_raw.shape[1]):
        obs = x_raw[m_all[:, j] > 0.5, j]
        if obs.size > 0:
            col_mean[j] = float(np.mean(obs))
            s = float(np.std(obs))
            col_std[j] = s if s > 1e-5 else 1.0

    x_norm = np.where(m_all > 0.5, (x_raw - col_mean) / col_std, 0.0).astype(np.float32)
    x_t = torch.tensor(x_norm)
    m_t = torch.tensor(m_all)

    torch.manual_seed(42)
    context_enc = GeoJEPAAreaEncoder(in_dim=len(FEATURE_ORDER), embed_dim=32)
    target_enc = copy.deepcopy(context_enc)
    for p in target_enc.parameters():
        p.requires_grad = False
    predictor = JEPAPredictor(embed_dim=32, num_masks=len(DETERMINISTIC_MASKS))

    optimizer = torch.optim.AdamW(
        list(context_enc.parameters()) + list(predictor.parameters()),
        lr=3e-3,
        weight_decay=1e-4,
    )

    final_loss = 0.0
    for epoch in range(epochs):
        total_loss = 0.0
        for mask_idx, hidden_cols in enumerate(DETERMINISTIC_MASKS):
            ctx_mask = m_t.clone()
            ctx_x = x_t.clone()
            ctx_mask[:, hidden_cols] = 0.0
            ctx_x[:, hidden_cols] = 0.0

            onehot = torch.zeros((x_t.shape[0], len(DETERMINISTIC_MASKS)), dtype=torch.float32)
            onehot[:, mask_idx] = 1.0

            with torch.no_grad():
                z_target = F.normalize(target_enc(x_t, m_t), dim=-1)

            z_ctx = context_enc(ctx_x, ctx_mask)
            z_pred = F.normalize(predictor(z_ctx, onehot), dim=-1)
            loss = F.smooth_l1_loss(z_pred, z_target)

            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            total_loss += float(loss.item())

            # EMA update of target encoder
            with torch.no_grad():
                for p_ctx, p_tgt in zip(context_enc.parameters(), target_enc.parameters()):
                    p_tgt.data.mul_(0.95).add_(p_ctx.data, alpha=0.05)

        final_loss = total_loss / len(DETERMINISTIC_MASKS)

    out_path = Path(checkpoint_path) if checkpoint_path else (cfg.data_dir / "geo_jepa_india.pt")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    torch.save(
        {
            "context_encoder_state_dict": context_enc.state_dict(),
            "col_mean": col_mean,
            "col_std": col_std,
            "feature_order": FEATURE_ORDER,
            "locations_used": evaluated_names,
            "epochs": epochs,
            "final_jepa_loss": round(final_loss, 6),
        },
        out_path,
    )
    print(
        f"Geo-JEPA pretraining complete on {len(evaluated_names)} Indian locations "
        f"({epochs} epochs, final loss={final_loss:.5f}) -> {out_path}"
    )
    return out_path


if __name__ == "__main__":
    pretrain_geo_jepa_on_india()
