"""BIS IS 1893 Seismic Zone collector (local official district/state reference)."""

from __future__ import annotations

from typing import Optional

from area_engine.config import EngineConfig
from area_engine.gate.lgd_lookup import load_lgd_reference, lookup_lgd_codes
from area_engine.store.cache import CacheStore
from area_engine.store.feature_schema import FeatureRecord
from area_engine.store.provenance import make_feature, make_unknown_feature

SOURCE_NAME = "Bureau of Indian Standards IS 1893 (Part 1):2016"
DATASET_VERSION = "2016-01-01"


def collect_seismic(
    state: Optional[str],
    district: Optional[str],
    config: EngineConfig,
    cache: CacheStore,
) -> dict[str, FeatureRecord]:
    """Return BIS seismic zone (II-V) for the resolved district/state."""
    _, _, rec = lookup_lgd_codes(state, district, config)
    if rec and rec.get("seismic_zone"):
        cache.record_source_health("bis_seismic", "ok", dataset_date=DATASET_VERSION)
        return {
            "seismic_zone": make_feature(
                "seismic_zone",
                rec["seismic_zone"],
                SOURCE_NAME,
                DATASET_VERSION,
                "zone",
                f"District-level BIS IS 1893 zone for {rec['district']}",
            )
        }

    ref = load_lgd_reference(str(config.data_dir / "lgd_districts.json"))
    norm_state = " ".join((state or "").upper().split())
    st_info = ref.get("states", {}).get(norm_state)
    if st_info and st_info.get("default_seismic_zone"):
        cache.record_source_health("bis_seismic", "ok", dataset_date=DATASET_VERSION)
        return {
            "seismic_zone": make_feature(
                "seismic_zone",
                st_info["default_seismic_zone"],
                SOURCE_NAME,
                DATASET_VERSION,
                "zone",
                f"State-level BIS IS 1893 zone for {norm_state}",
            )
        }

    return {
        "seismic_zone": make_unknown_feature(
            "seismic_zone", SOURCE_NAME, "State/district not resolved for seismic zone lookup.", DATASET_VERSION, "zone"
        )
    }
