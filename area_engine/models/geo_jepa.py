"""Phase 6 / Track B: Geo-JEPA Area Embedding Encoder & Real-Price Valuation Gate.

Strictly follows Roadmap Section 13:
- Self-supervised Geo-JEPA representation learning on real area features (no prices needed).
- Price valuation & fast-track remain DISABLED until trained and validated on real
  held-out house price data (typical error < 15%).
- Zero synthetic price generation and zero `random` module usage.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np
import torch
import torch.nn as nn

from area_engine.store.feature_schema import AreaReport


FEATURE_ORDER = [
    "dist_nearest_nh_km",
    "dist_nearest_major_road_km",
    "drive_time_town_min",
    "dist_school_km",
    "dist_hospital_km",
    "dist_bank_atm_km",
    "dist_market_km",
    "worldcover_builtup_pct",
    "building_count_500m",
    "s2_ndvi_median",
    "s2_ndbi_median",
    "elevation_m",
    "slope_deg",
    "hand_m",
    "jrc_max_extent_1km_pct",
    "dist_coast_km",
]


class GeoJEPAAreaEncoder(nn.Module):
    """Deterministic PyTorch Context/Target Encoder for real-data Area Intelligence vectors."""

    def __init__(self, in_dim: int = len(FEATURE_ORDER), embed_dim: int = 32):
        super().__init__()
        torch.manual_seed(42)
        self.net = nn.Sequential(
            nn.Linear(in_dim * 2, 64),  # value + availability mask
            nn.LayerNorm(64),
            nn.GELU(),
            nn.Linear(64, embed_dim),
        )

    def forward(self, x: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
        """Encode normalized feature values concatenated with observed-data mask."""
        return self.net(torch.cat([x, mask], dim=-1))


@dataclass(frozen=True)
class ValuationReadinessStatus:
    """Explicit gate status for Phase 6 house-price valuation."""

    fast_track_enabled: bool = False
    price_model_trained: bool = False
    held_out_mape_pct: Optional[float] = None
    required_max_mape_pct: float = 15.0
    reason: str = (
        "Fast-track and automated house valuation are disabled per Roadmap Section 13 "
        "until real Track-B house price data (300-1,000 verified sales/valuations) is "
        "collected and passes <15% error on held-out districts."
    )


def report_to_feature_vector(report: AreaReport) -> tuple[np.ndarray, np.ndarray]:
    """Extract deterministic numeric vector and availability mask from an AreaReport."""
    vals = np.zeros(len(FEATURE_ORDER), dtype=np.float32)
    mask = np.zeros(len(FEATURE_ORDER), dtype=np.float32)
    for idx, fname in enumerate(FEATURE_ORDER):
        rec = report.features.get(fname)
        if rec is not None and rec.status == "found" and rec.value is not None:
            vals[idx] = float(rec.value)
            mask[idx] = 1.0
    return vals, mask


def get_valuation_readiness() -> ValuationReadinessStatus:
    """Return current Phase 6 valuation readiness (always disabled without real price data)."""
    return ValuationReadinessStatus()
