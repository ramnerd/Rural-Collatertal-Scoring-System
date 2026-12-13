# Vastu Area Intelligence Engine

**A Real-Data, Sourced, Deterministic Geospatial Location Evaluator for Rural and Small-Town Collateral in India**

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)
[![Django & DRF](https://img.shields.io/badge/API-Django%20%2B%20DRF-092E20.svg)](https://www.django-rest-framework.org/)
[![Zero Randomness](https://img.shields.io/badge/RNG%20Policy-Zero%20Random%20(AST%20Verified)-success.svg)](#9-verification-testing--quality-gates)
[![Phase 6 Gate](https://img.shields.io/badge/Auto%20Valuation-Gated%20(Track%20B%20Required)-orange.svg)](#7-phase-6--track-b-geo-jepa--honest-valuation-gate)

---

## Table of Contents
1. [Executive Summary & Problem Statement](#1-executive-summary--problem-statement)
2. [Core Engineering Principles](#2-core-engineering-principles)
3. [System Architecture](#3-system-architecture)
4. [Repository Structure](#4-repository-structure)
5. [Geospatial & Remote Sensing Engineering Deep Dive](#5-geospatial--remote-sensing-engineering-deep-dive)
6. [Deterministic Caching, Provenance & Fault Isolation](#6-deterministic-caching-provenance--fault-isolation)
7. [Transparent YAML Scoring Engine & Confidence Quantification](#7-transparent-yaml-scoring-engine--confidence-quantification)
8. [Phase 6 / Track B: Geo-JEPA & Honest Valuation Gate](#8-phase-6--track-b-geo-jepa--honest-valuation-gate)
9. [Django REST API & Interactive Leaflet Map UI](#9-django-rest-api--interactive-leaflet-map-ui)
10. [Verification, Testing & Quality Gates](#10-verification-testing--quality-gates)
11. [Installation, Local Server & Google Colab](#11-installation-local-server--google-colab)
12. [Scaling from Pilot to Pan-India Deployment](#12-scaling-from-pilot-to-pan-india-deployment)
13. [Open-Data Attributions](#13-open-data-attributions)

---

## 1. Executive Summary & Problem Statement

The legacy Vastu / GEO-JEPA prototype suffered from critical reliability defects: all 30 location features were generated using random numbers, the valuation model was trained on 400 synthetic houses, and the web application made zero live geospatial calls. Consequently, the prototype could assign property values to coordinates in the Arabian Sea, return different outputs for the same property across restarts, and fast-track loans without real-world evidence.

The **Vastu Area Intelligence Engine** replaces that simulated layer with a **measured, sourced, and repeatable** geospatial evaluation pipeline built specifically for Indian rural, peri-urban, and small-town collateral:

* **Rejects invalid locations upfront**: Stops points in water, outside India, or with administrative mismatches before any downstream scoring runs.
* **Measures real connectivity & amenities**: Computes exact metric distances in local UTM projections to National Highways (`NH`), State Highways (`SH`), major roads, schools, hospitals, banks/ATMs, markets, railway stations, bus stands, and nuisance sites, plus live OSRM driving time to the nearest district HQ/town.
* **Extracts real satellite & terrain signals**: Reads Cloud-Optimized GeoTIFF (COG) windows from ESA WorldCover (10 m), Copernicus Sentinel-2 L2A (20 m/10 m spectral indices), Copernicus DEM GLO-30 (30 m elevation, slope, TPI, low-lying index, HAND), and JRC Global Surface Water (1984–2021 flood history).
* **Integrates Indian hazard & regulatory datasets**: Maps BIS IS 1893 seismic zones (`II–V`), IMD/NDMA coastal & cyclone hazard classes, Census of India 2011 demographics, and CGWB Dynamic Ground Water Resources categories.
* **Outputs an auditable Area Report & PDF**: Every single line item carries its data source, dataset date, resolution, and status (`found`, `unknown`, or `not_found_in_map_data`), with deterministic repeatability across restarts.

---

## 2. Core Engineering Principles

| Principle | Engineering Implementation |
| :--- | :--- |
| **Real Data Only** | Strictly **zero `random` module**, zero `numpy.random`, zero hash-based synthetic values, and zero silent fallbacks. Enforced automatically via AST static analysis in `tests/test_no_random.py`. |
| **Same Input, Same Output** | Every external API and raster query is persisted in SQLite (`data/cache.sqlite`) keyed by `round(lat, 5):round(lon, 5):source:dataset_version`. Report IDs are deterministic SHA-256 hashes of `(lat, lon, profile, rules_version, engine_version)`. |
| **Full Provenance** | Every feature is wrapped in a versioned Pydantic `FeatureRecord` storing `value`, `unit`, `detail`, `source`, `dataset_date`, `fetched_at`, `resolution_m`, `status`, `reason`, `engine_version`, and `rules_version`. |
| **Fail-Safe & Honest** | Water or non-India coordinates terminate at Stage 1 with `overall_score = null` and `confidence_label = "rejected"`. When a live service times out or a village has sparse OpenStreetMap coverage, the feature is marked `unknown` or `not_found_in_map_data`, lowering `confidence_score` and routing the case to a human valuer. |
| **Modular Isolation** | Each data source is an isolated collector executed inside a `ThreadPoolExecutor(max_workers=6)`. An outage in Overpass API never blocks Sentinel-2, DEM, JRC, OSRM, or local hazard layers. |
| **Honest Phase 6 Gating** | Automated house-price prediction and loan fast-tracking remain **disabled** (`fast_track_enabled = False`) until real Track-B house price data is collected and validated below 15% held-out error. |

---

## 3. System Architecture

```mermaid
flowchart TD
    IN["Input: lat, lon, profile (town/peri_urban/village), optional stated_state/district"] --> GATE

    subgraph GATE["Stage 1: Location Gate (area_engine/gate/)"]
        G1["India BBox + Natural Earth 1:50m Polygon + 25 km Border Flag"]
        G2["Nominatim Reverse Geocode + LGD Code Lookup & Mismatch Flag"]
        G3["ESA WorldCover 10m Pixel Check (Class 80 = Water -> Reject)"]
        G1 --> G2 --> G3
    end

    GATE -- "Gate Failed (Water / Outside India)" --> REJ["Rejected AreaReport (No Score, Saved to SQLite)"]
    GATE -- "Gate Passed" --> COLL

    subgraph COLL["Stage 2: Parallel Data Collectors (area_engine/collectors/)"]
        C1["OSM Roads & Amenities (Overpass + UTM)"]
        C2["OSRM Driving Route to District HQ"]
        C3["Planetary Computer STAC: WorldCover, DEM GLO-30, JRC GSW"]
        C4["Earth Search STAC: Sentinel-2 L2A Cloud-Masked Indices"]
        C5["Local Indian Layers: BIS Seismic, IMD Cyclone, Census, CGWB"]
        C6["NASA VIIRS (Token-Gated) & Valuer Land Use"]
    end

    COLL --> STORE["Stage 3: SQLite Cache & Pydantic Feature Store (area_engine/store/)"]
    STORE --> SCORE["Stage 4: Transparent YAML Scoring Engine (area_engine/scoring/)"]
    SCORE --> REP["Stage 5: Template Report Builder + PDF Export (area_engine/report/)"]
    REP --> API["Django REST API + Interactive Leaflet Map UI (api/)"]
    STORE --> JEPA["Phase 6: Geo-JEPA Deterministic Encoder (area_engine/models/)"]
```

---

## 4. Repository Structure

```text
vastu/
├── area_engine/
│   ├── __init__.py                 # ENGINE_VERSION ("area-engine 1.0"), RULES_VERSION ("scoring 1.0")
│   ├── config.py                   # Immutable EngineConfig loaded from .env / environment variables
│   ├── pipeline.py                 # 5-stage orchestrator (Gate -> ThreadPool Collectors -> Scoring -> Report)
│   ├── gate/
│   │   ├── boundaries.py           # India bbox, Natural Earth 1:50m polygon, 25km AEQD border flag, Nominatim
│   │   ├── water_check.py          # Dual land/water check (polygon + ESA WorldCover class 80)
│   │   └── lgd_lookup.py           # LGD state/district code mapping & stated-district mismatch check
│   ├── collectors/
│   │   ├── base.py                 # Dynamic UTM EPSG projection, Haversine, Overpass retry, COG window reader
│   │   ├── osm_roads.py            # Nearest NH/SH (regex ref tags), major road, access road within 250 m
│   │   ├── osm_amenities.py        # School, hospital, bank/ATM, market, police, post, rail, bus, buildings, nuisances
│   │   ├── routing.py              # OSRM driving distance (km) & duration (min) to nearest reference town/HQ
│   │   ├── worldcover.py           # ESA WorldCover 10 m STAC point class + 500 m land-cover percentages
│   │   ├── sentinel2.py            # Earth Search Sentinel-2 L2A 12-month SCL cloud-masked median indices
│   │   ├── dem_terrain.py          # Copernicus DEM GLO-30: elevation, slope, TPI, low-lying index, HAND
│   │   ├── surface_water.py        # JRC Global Surface Water: 500 m occurrence & 1 km max extent
│   │   ├── viirs.py                # NASA Black Marble VIIRS (reports honest unknown without NASA_EARTHDATA_TOKEN)
│   │   ├── seismic.py              # BIS IS 1893:2016 seismic zones (II-V)
│   │   ├── coast_cyclone.py        # Metric UTM distance to Indian coastline + IMD/NDMA cyclone hazard class
│   │   ├── census.py               # Census of India 2011 district population & 2001-2011 decadal growth %
│   │   ├── groundwater.py          # CGWB Dynamic Ground Water assessment block category
│   │   └── landuse.py              # Verified valuer land-use input or explicit unknown
│   ├── store/
│   │   ├── feature_schema.py       # Pydantic v2 models (FeatureRecord, GateResult, SubScore, AreaReport, SourceHealth)
│   │   ├── cache.py                # SQLite cache, saved_reports store, source_health telemetry, SHA-256 report IDs
│   │   └── provenance.py           # Provenance constructors & open-data attributions
│   ├── scoring/
│   │   ├── engine.py               # YAML rule evaluator, sub-scores, overall score, confidence score, valuer routing
│   │   └── rules/
│   │       ├── town.yaml           # Urban / town thresholds and weights
│   │       ├── peri_urban.yaml     # Peri-urban / census-town thresholds and weights
│   │       └── village.yaml        # Rural / village thresholds and weights (avoids penalizing rural density)
│   ├── report/
│   │   ├── builder.py              # Deterministic pros/cons/unknowns formatter with source & date per line
│   │   └── pdf_export.py           # Pure-Python PDF report generator via fpdf2
│   └── models/
│       ├── geo_jepa.py             # Deterministic PyTorch GeoJEPAAreaEncoder & ValuationReadinessStatus gate
│       └── pretrain_jepa.py        # Self-supervised JEPA pretraining on real Indian district locations
├── api/
│   ├── manage.py                   # Django management CLI
│   ├── vastu_site/                 # Django settings (DRF throttling, JSONRenderer), URLs, WSGI
│   └── area_api/
│       ├── views.py                # REST endpoints + Bearer token auth + PDF download
│       ├── urls.py                 # API & UI URL routing
│       └── templates/
│           └── leaflet_map.html    # Interactive Leaflet UI (Esri Street & Satellite layers, presets, PDF link)
├── data/
│   ├── india_boundary.geojson      # Natural Earth 1:50m India land boundary polygon
│   ├── india_coastline.geojson     # Natural Earth 1:50m coastline clipped to India
│   ├── lgd_districts.json          # All 36 States/UTs LGD codes + 20 reference districts (BIS, IMD, Census, CGWB)
│   └── geo_jepa_india.pt           # Pretrained Geo-JEPA checkpoint (trained on 6 real Indian district HQs)
├── tests/
│   ├── test_no_random.py           # AST static check enforcing zero random/RNG usage
│   ├── test_gate.py                # Arabian Sea, Kathmandu, Chilika/Hussain Sagar water, Narasannapeta mismatch
│   ├── test_collectors.py          # Outage simulation, thin-map handling, metric distance & SQLite caching
│   ├── test_scoring.py             # Profile scoring, PDF generation, Geo-JEPA determinism & valuation gate
│   └── test_api.py                 # Django test client end-to-end API & PDF tests
├── colab/
│   └── Vastu_Area_Intelligence_Engine_Colab.ipynb  # Self-contained Google Colab runner
├── pyproject.toml
├── requirements.txt
└── .env.example
```

---

## 5. Geospatial & Remote Sensing Engineering Deep Dive

### 5.1 Stage 1: Location Gate (`area_engine/gate/`)
Before any external satellite or road collector is invoked, `run_location_gate()` executes three sequential checks:
1. **India Boundary & Border Proximity (`boundaries.py`)**:
   * Fast bounding-box check (`6.4°N–37.2°N, 68.1°E–97.5°E`) followed by `shapely.prepared.prep()` point-in-polygon testing against `data/india_boundary.geojson`.
   * Projects the boundary into a local **Azimuthal Equidistant (`+proj=aeqd`)** coordinate system centered on `(lat, lon)` to compute exact metric distance to the international border and set `border_area_flag = True` when within `25.0 km`.
   * Queries OpenStreetMap Nominatim (`zoom=14`) to resolve `country_code`, `state`, `district`, `sub_district`, and `village_or_town`. Any non-`"in"` country code (e.g., Kathmandu `27.7172, 85.3240` -> `"np"`) is rejected.
2. **Water Verification (`water_check.py`)**:
   * Confirms the coordinate is on land using both the India land polygon and **ESA WorldCover 10 m** at the exact pixel. If `point_class == 80` (Permanent Water Bodies), the gate rejects the point immediately.
3. **LGD Lookup & Mismatch Detection (`lgd_lookup.py`)**:
   * Maps resolved state and district names (with alias normalization) to official **Local Government Directory (LGD)** codes in `data/lgd_districts.json` and flags `stated_mismatch = True` if the user-supplied state or district disagrees with the resolved geography.

### 5.2 Dynamic Metric Projections (`collectors/base.py`)
Geographic degrees (`EPSG:4326`) distort distances across latitudes. Every geometric distance calculation (OSM highways, amenities, nuisance sites, and Indian coastline) dynamically transforms geometries into the local **WGS84 UTM North** zone:
$$\text{EPSG} = 32600 + \left\lfloor \frac{\text{lon} + 180}{6} \right\rfloor + 1$$

### 5.3 Windowed Cloud-Optimized GeoTIFF (COG) Reads
Downloading full Sentinel-2 or DEM tiles (~500 MB–1 GB each) is infeasible for real-time evaluation. Using `pystac-client`, `planetary-computer` URL signing, and `rasterio.windows.from_bounds`, `read_cog_window()` issues HTTP range requests to read **only the 200 m–1,000 m square pixel window** surrounding `(lat, lon)`.

### 5.4 Cloud-Masked Sentinel-2 L2A Spectral Indices (`collectors/sentinel2.py`)
Queries Earth Search AWS STAC (`sentinel-2-l2a`) over the trailing **365 days** with scene cloud cover `< 20%`, taking up to the 4 clearest scenes. Uses the **Scene Classification Layer (SCL)** to retain only valid surface pixels (`4=Vegetation`, `5=Not-Vegetated`, `6=Water`, `7=Unclassified`) while masking clouds, cirrus, and shadows, then computes the 200 m window median of:
* **NDVI** (Vegetation): $(\text{NIR} - \text{Red}) / (\text{NIR} + \text{Red})$
* **NDBI** (Built-up): $(\text{SWIR}_{16} - \text{NIR}) / (\text{SWIR}_{16} + \text{NIR})$
* **MNDWI** (Water): $(\text{Green} - \text{SWIR}_{16}) / (\text{Green} + \text{SWIR}_{16})$
* **BSI** (Bare Soil): $((\text{SWIR}_{16} + \text{Red}) - (\text{NIR} + \text{Blue})) / ((\text{SWIR}_{16} + \text{Red}) + (\text{NIR} + \text{Blue}))$

### 5.5 Terrain & Flood Topography (`collectors/dem_terrain.py` & `surface_water.py`)
* **Copernicus DEM GLO-30**: Reads a 500 m radius window to compute center `elevation_m`, `slope_deg` (3×3 central finite differences), `tpi_m` (Topographic Position Index = center elevation minus neighborhood mean), `low_lying_index` (fraction of 500 m neighborhood strictly higher than the point), and `hand_m` (Height Above Nearest Drainage = height above the 5th-percentile local drainage floor).
* **JRC Global Surface Water**: Reads `occurrence` (500 m radius, % pixels with `>10%` historical water occurrence) and `extent` (1 km radius, % pixels ever inundated during 1984–2021).

### 5.6 OpenStreetMap & OSRM Routing (`osm_roads.py`, `osm_amenities.py`, `routing.py`)
* **Highways**: Matches `highway` ways (`motorway`, `trunk`, `primary`, `secondary`) using regex patterns `\bNH[\s\-]*\d+[A-Z]*\b` and `\bSH[\s\-]*\d+[A-Z]*\b` so a road is labeled National or State Highway only when its `ref` tag supports it.
* **Amenities & Nuisances**: Queries schools, hospitals/clinics, banks/ATMs, markets, police stations, post offices, railway stations, and bus stops within 15 km, `building` footprints within 500 m, and nuisance features (`industrial`, `landfill`, `quarry`, `power=line`, `railway=rail`). Missing amenities are explicitly recorded as `status="not_found_in_map_data"`—never `"none exists"`.
* **Driving Time**: Queries OSRM (`/route/v1/driving/`) from `(lat, lon)` to the nearest district HQ in `data/lgd_districts.json` for real driving distance (`km`) and duration (`min`).

---

## 6. Deterministic Caching, Provenance & Fault Isolation

Every feature record in `AreaReport.features` conforms to the Pydantic `FeatureRecord` schema:

```json
{
  "feature": "dist_nearest_nh_km",
  "value": 1.37,
  "unit": "km",
  "detail": "NH-16",
  "source": "OpenStreetMap (Overpass API)",
  "dataset_date": "live",
  "fetched_at": "2026-11-29T14:15:00Z",
  "resolution_m": null,
  "status": "found",
  "reason": null,
  "engine_version": "area-engine 1.0",
  "rules_version": "scoring 1.0"
}
```

### Cache & Reliability Policy (`area_engine/store/cache.py`)
* **Deterministic Cache Key**: `f"{round(lat, 5):.5f}:{round(lon, 5):.5f}:{source}:{dataset_version}"` (~1.1 m coordinate precision).
* **Per-Source TTLs**: `Sentinel-2` (90 days), `OSM/OSRM` (30 days), `Nominatim` (90 days), `WorldCover / DEM / JRC / VIIRS` (365 days).
* **Failure Caching**: Transient HTTP errors (timeouts, `502 Bad Gateway`) are cached for `300 s` (`ttl_failure_sec`) so failing upstream APIs are not hammered, while recording operational telemetry in the `source_health` SQLite table.
* **Verbatim Report Replay**: Full `AreaReport` JSON documents are stored in `saved_reports` under a deterministic 16-character SHA-256 `report_id` so `GET /api/v1/area/{report_id}` returns the exact report produced.

---

## 7. Transparent YAML Scoring Engine & Confidence Quantification

Scoring rules live in human-reviewable YAML files ([town.yaml](file:///c:/Users/ramnerd/Desktop/vastu/area_engine/scoring/rules/town.yaml), [peri_urban.yaml](file:///c:/Users/ramnerd/Desktop/vastu/area_engine/scoring/rules/peri_urban.yaml), [village.yaml](file:///c:/Users/ramnerd/Desktop/vastu/area_engine/scoring/rules/village.yaml)) so thresholds and weights can be tuned during field validation without modifying Python code.

* **Profile-Aware Thresholds**: A village is evaluated against rural thresholds (e.g., NH within 12 km = `pro`, 5% built-up = `pro`, `0.15` weight on development and `0.25` on natural hazards) rather than being penalized by urban density standards.
* **Sub-Scores & Overall Score**: Each evaluated check (`min_numeric`, `max_numeric`, or `categorical`) maps to `pro` (`100.0`), `neutral` (`60.0`), `con` (`15.0`), or `unknown` (excluded from the numerator and denominator of the sub-score). Group sub-scores are combined using normalized group weights.
* **Separate Data Confidence Score**:
  $$\text{confidence\_score} = \frac{\text{found\_checks}}{\text{total\_checks}} \times 100$$
  * `>= 75%` -> `high` (*Proceed to valuer review*)
  * `45%–74.9%` -> `medium` (*Route to human valuer with flagged data gaps*)
  * `< 45%` -> `low` (*Route to human valuer; manual verification required*)
* **Template-Locked Explanations**: `report/builder.py` formats `pros`, `cons`, and `unknowns` strictly from YAML templates + measured values + `[Source: ..., date]` tags, preventing hallucinated text.

---

## 8. Phase 6 / Track B: Geo-JEPA & Honest Valuation Gate

Implemented in [geo_jepa.py](file:///c:/Users/ramnerd/Desktop/vastu/area_engine/models/geo_jepa.py) and [pretrain_jepa.py](file:///c:/Users/ramnerd/Desktop/vastu/area_engine/models/pretrain_jepa.py):

1. **Architecture**:
   * `GeoJEPAAreaEncoder`: Takes a 16-dimensional numeric feature vector concatenated with a 16-dimensional binary availability mask (`in_dim * 2 = 32`), passing through `Linear(32, 64) -> LayerNorm -> GELU -> Linear(64, 32)`.
   * `JEPAPredictor`: Predicts the EMA-updated target encoder's normalized latent embedding from a masked context embedding + deterministic mask one-hot vector using `F.smooth_l1_loss`.
   * **Deterministic Masking**: Cycles through 4 semantic feature-group masks (connectivity, amenities, built-up/satellite, terrain/flood/coast) without using any random number generator.
2. **Local Pretraining Result**:
   * Executed `pretrain_geo_jepa_on_india(max_locations=6, epochs=60)` over live geospatial features from 6 Indian district HQs (`Srikakulam`, `Kallakurichi`, `Chennai`, `Pune`, `Mumbai`, `Nashik`).
   * Saved checkpoint `data/geo_jepa_india.pt` (`final_jepa_loss = 0.00003`).
3. **Valuation Readiness Gate**:
   * `get_valuation_readiness()` enforces `fast_track_enabled = False` and `price_model_trained = False` until Track-B collects 300–1,000 verified property transactions/valuations and passes `< 15%` error on held-out districts.

---

## 9. Django REST API & Interactive Leaflet Map UI

| Method & Path | Purpose |
| :--- | :--- |
| `GET /` | Interactive Leaflet Map UI ([leaflet_map.html](file:///c:/Users/ramnerd/Desktop/vastu/api/area_api/templates/leaflet_map.html)) using **Esri World Street Map** & **Esri Satellite** layers (avoids OSM/CARTO localhost tile blocks), coordinate click-to-evaluate, preset buttons, and PDF download link. |
| `POST /api/v1/area/evaluate` | Accepts JSON `{lat, lon, profile, stated_state?, stated_district?, valuer_land_use_zone?, valuer_land_use_source?}` and returns the full `AreaReport` JSON. |
| `GET /api/v1/area/{report_id}` | Retrieves a previously generated `AreaReport` verbatim from SQLite. |
| `GET /api/v1/area/{report_id}/pdf` | Streams the generated `fpdf2` PDF Area Report (`application/pdf`). |
| `GET /api/v1/sources/status` | Returns per-source health telemetry (`ok`, `error`, `unconfigured`, `last_success_at`, `last_error`) and Phase 6 `valuation_gate` status. |
| `GET /api/v1/rules` | Exposes all active YAML scoring thresholds and weights (`town`, `peri_urban`, `village`) for full auditability. |

Security controls include DRF `AnonRateThrottle` (`60/minute`), optional `AREA_ENGINE_API_TOKEN` Bearer authentication, `DJANGO_DEBUG=False` default, and strict WGS84 input validation.

---

## 10. Verification, Testing & Quality Gates

### Automated Test Suite (`python -m pytest`)
All **12 automated tests** pass:
* `tests/test_no_random.py` — AST scan across every `.py` file in `area_engine/` and `api/` confirming zero imports or calls to `random`, `secrets`, `np.random`, or `torch.rand*`.
* `tests/test_gate.py` — Verifies rejection of Arabian Sea `(15.0, 70.0)`, rejection of Kathmandu `(27.7172, 85.3240)`, rejection of WorldCover permanent water (`class 80`), and acceptance + LGD lookup + district mismatch flagging for Narasannapeta, Srikakulam (`18.4150, 84.0450`).
* `tests/test_collectors.py` — Simulates Overpass `504 Gateway Timeout` (verifies `status="unknown"` without crash), thin map coverage (`status="not_found_in_map_data"`), metric UTM distance + SQLite cache hit (`mock.call_count == 1` across 2 calls), and unconfigured `NASA_EARTHDATA_TOKEN`.
* `tests/test_scoring.py` — Validates YAML scoring, provenance-tagged pros/cons/unknowns, PDF creation (`fpdf2`), deterministic `GeoJEPAAreaEncoder` inference, and `fast_track_enabled is False`.
* `tests/test_api.py` — Tests `/api/v1/rules`, `/api/v1/sources/status`, `/api/v1/area/evaluate`, `/api/v1/area/{report_id}`, and `/api/v1/area/{report_id}/pdf` via Django's test client.

### Observed Live End-to-End Verification
* **Arabian Sea `(15.0, 70.0)`**: Rejected at Stage 1 (`Location is outside India land boundary`), no score generated.
* **Narasannapeta, Srikakulam (`18.4150, 84.0450`, `village` profile)**: Passed Stage 1 (`Srikakulam District`, LGD `519`), scored `83.4/100` with `50.0%` confidence (`6` pros, `2` cons, `9` unknowns — `overpass-api.de` timed out at `25.0 s` and was honestly recorded as `unknown`), produced identical scores on repeat execution, and exported a `5,913`-byte PDF report.

---

## 11. Installation, Local Server & Google Colab

### Local Setup
```bash
git clone <your-repo-url>
cd vastu
pip install -r requirements.txt
cp .env.example .env
python -m pytest
```

### Start the Local Django Server & Map UI
```bash
python api/manage.py runserver 127.0.0.1:8000 --noreload
```
Open **`http://127.0.0.1:8000/`** in Chrome, Brave, or Edge.

### Run in Google Colab
Open [colab/Vastu_Area_Intelligence_Engine_Colab.ipynb](file:///c:/Users/ramnerd/Desktop/vastu/colab/Vastu_Area_Intelligence_Engine_Colab.ipynb) in Google Colab, mount Google Drive or upload the project directory, and run all cells to:
1. Install `requirements.txt`.
2. Run the full `pytest` verification suite.
3. Evaluate live Indian test locations and verify deterministic repeatability.
4. Export a PDF Area Report and run `GeoJEPAAreaEncoder` inference.
5. Serve the Django + Leaflet Map UI directly inside Colab via `google.colab.output.serve_kernel_port_as_iframe(8000)`.

---

## 12. Scaling from Pilot to Pan-India Deployment

To move from pilot usage to high-throughput pan-India deployment:
1. **Eliminate Public Overpass/OSRM Rate Limits**: Download the **Geofabrik India OSM extract** locally and run a self-hosted **OSRM** container (`OSRM_BASE_URL` in `.env`).
2. **Complete Official Reference Tables**: Load all ~780 Indian districts and 600,000+ villages (Survey-of-India-consistent DataMeet/LGD boundaries, Census 2011 village tables, CGWB block assessments) into GeoParquet / DuckDB.
3. **Enable VIIRS Night Lights**: Configure a free `NASA_EARTHDATA_TOKEN` in `.env`.
4. **Train Phase 6 Valuation Model**: Collect 300–1,000 verified real property prices (Track B), pretrain `GeoJEPAAreaEncoder` across all districts, and unlock fast-tracking only after passing `< 15%` error on spatially held-out districts.

---

## 13. Open-Data Attributions

* **OpenStreetMap**: Map data © OpenStreetMap contributors (ODbL).
* **OSRM**: Routing powered by OSRM using OpenStreetMap data (ODbL).
* **ESA WorldCover**: Land cover © ESA WorldCover project / Copernicus Sentinel data.
* **Copernicus Sentinel-2 L2A & DEM GLO-30**: © ESA / DLR e.V. / Airbus (via Earth Search AWS & Microsoft Planetary Computer).
* **JRC Global Surface Water**: © EC JRC / Google.
* **NASA Black Marble VIIRS**: NASA LAADS DAAC.
* **Indian Public Datasets**: Bureau of Indian Standards (IS 1893), India Meteorological Department (IMD / NDMA), Census of India, Central Ground Water Board (CGWB), and Local Government Directory (`lgdirectory.gov.in`).
