import asyncio
import csv
import io
import os
from datetime import date, datetime, timedelta, timezone
from math import ceil, floor
from pathlib import Path
from urllib.parse import quote

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from app.model import (
    DEMO_DISCLAIMER,
    GRID_RESOLUTION_DEGREES,
    LATITUDE_CELL_COUNT,
    LONGITUDE_CELL_COUNT,
    MODEL_DISCLAIMER,
    MODEL_PATH,
    TARGET_DEFINITION,
    TrainedFireModel,
    demo_risk_score,
    load_trained_model,
    predict_probabilities,
    risk_level,
)
from app.schemas import (
    FireFeature,
    FireFeatureCollection,
    FireGeometry,
    FireMetadata,
    FireProperties,
    FireSourceDiagnostics,
    RiskFeature,
    RiskFeatureCollection,
    RiskGeometry,
    RiskMetadata,
    RiskProperties,
)

load_dotenv(Path(__file__).resolve().parents[2] / ".env.local")

TRAINED_MODEL = load_trained_model(MODEL_PATH)
FIRMS_SOURCES = (
    "VIIRS_NOAA20_NRT",
    "VIIRS_NOAA21_NRT",
    "VIIRS_SNPP_NRT",
)
FIRMS_DAY_RANGE = 2
FIRMS_LOOKBACK = timedelta(hours=24)
FIRMS_DISCLAIMER = (
    "Satellite thermal detections indicate observed heat, not a confirmed fire "
    "perimeter or a forecast. Detection times and coverage vary by satellite pass."
)
app = FastAPI(title="Wildfire Risk API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["GET"],
    allow_headers=["*"],
)


def _build_features(
    west: float,
    south: float,
    east: float,
    north: float,
    day_offset: int,
    target_date: date | None = None,
    model_artifact: TrainedFireModel | None = TRAINED_MODEL,
) -> list[RiskFeature]:
    resolution = GRID_RESOLUTION_DEGREES
    first_longitude_index = max(0, floor((west + 180) / resolution))
    after_last_longitude_index = min(
        LONGITUDE_CELL_COUNT,
        ceil((east + 180) / resolution - 1e-10),
    )
    first_latitude_index = max(0, floor((south + 90) / resolution))
    after_last_latitude_index = min(
        LATITUDE_CELL_COUNT,
        ceil((north + 90) / resolution - 1e-10),
    )
    cells = []
    centers = []
    for latitude_index in range(first_latitude_index, after_last_latitude_index):
        cell_south = -90 + latitude_index * resolution
        cell_north = cell_south + resolution
        for longitude_index in range(
            first_longitude_index,
            after_last_longitude_index,
        ):
            cell_west = -180 + longitude_index * resolution
            cell_east = cell_west + resolution
            center_latitude = (cell_south + cell_north) / 2
            center_longitude = (cell_west + cell_east) / 2
            cells.append(
                (latitude_index, longitude_index, cell_west, cell_south, cell_east, cell_north)
            )
            centers.append((center_latitude, center_longitude))

    if model_artifact is None:
        probabilities = [
            demo_risk_score(latitude, longitude, day_offset) / 100
            for latitude, longitude in centers
        ]
    else:
        valid_date = target_date or (
            datetime.now(timezone.utc).date() + timedelta(days=day_offset)
        )
        probabilities = predict_probabilities(model_artifact, centers, valid_date)

    features = []
    for cell, probability in zip(cells, probabilities):
        (
            latitude_index,
            longitude_index,
            cell_west,
            cell_south,
            cell_east,
            cell_north,
        ) = cell
        score = round(probability * 100)
        ring = [
            [cell_west, cell_south],
            [cell_east, cell_south],
            [cell_east, cell_north],
            [cell_west, cell_north],
            [cell_west, cell_south],
        ]
        features.append(
            RiskFeature(
                id=f"{latitude_index}:{longitude_index}",
                geometry=RiskGeometry(coordinates=[ring]),
                properties=RiskProperties(
                    risk_score=score,
                    probability=probability,
                    risk_level=risk_level(probability),
                    day_offset=day_offset,
                    is_demo=model_artifact is None,
                ),
            )
        )
    return features


@app.get("/api/v1/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def parse_firms_csv(csv_text: str) -> tuple[list[FireFeature], int, int]:
    reader = csv.DictReader(io.StringIO(csv_text))
    required_columns = {
        "latitude",
        "longitude",
        "bright_ti4",
        "acq_date",
        "acq_time",
        "satellite",
        "confidence",
        "frp",
        "daynight",
    }
    if reader.fieldnames is None or not required_columns.issubset(reader.fieldnames):
        raise ValueError("NASA FIRMS returned an unexpected CSV format.")

    features = []
    csv_rows = 0
    skipped_rows = 0
    for row in reader:
        csv_rows += 1
        try:
            latitude = float(row["latitude"])
            longitude = float(row["longitude"])
            if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                skipped_rows += 1
                continue
            brightness = float(row["bright_ti4"])
            frp = float(row["frp"])
            observed_at = datetime.strptime(
                f"{row['acq_date']} {str(row['acq_time']).zfill(4)}",
                "%Y-%m-%d %H%M",
            ).replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            skipped_rows += 1
            continue

        features.append(
            FireFeature(
                id=f"{row['satellite']}:{row['acq_date']}:{row['acq_time']}:{latitude}:{longitude}",
                geometry=FireGeometry(coordinates=[longitude, latitude]),
                properties=FireProperties(
                    observed_at=observed_at,
                    brightness_kelvin=brightness,
                    confidence=row["confidence"],
                    fire_radiative_power_mw=frp,
                    satellite=row["satellite"],
                    daynight=row["daynight"],
                ),
            )
        )
    return features, csv_rows, skipped_rows


def filter_fires_to_window(
    features: list[FireFeature],
    window_start: datetime,
    window_end: datetime,
) -> list[FireFeature]:
    return [
        feature
        for feature in features
        if window_start <= feature.properties.observed_at <= window_end
    ]


@app.get("/api/v1/fires", response_model=FireFeatureCollection)
async def get_fire_detections(
    west: float = Query(ge=-180, le=180),
    south: float = Query(ge=-90, le=90),
    east: float = Query(ge=-180, le=180),
    north: float = Query(ge=-90, le=90),
) -> FireFeatureCollection:
    if west >= east or south >= north:
        raise HTTPException(
            status_code=422,
            detail="Bounds must have west < east and south < north.",
        )

    map_key = os.getenv("NASA_FIRMS_API_KEY")
    if not map_key:
        raise HTTPException(
            status_code=503,
            detail="NASA_FIRMS_API_KEY is missing from the backend environment.",
        )

    encoded_key = quote(map_key, safe="")
    area = f"{west},{south},{east},{north}"
    window_end = datetime.now(timezone.utc)
    window_start = window_end - FIRMS_LOOKBACK
    async with httpx.AsyncClient(timeout=20) as client:
        async def fetch_source(
            source: str,
        ) -> tuple[
            str,
            list[FireFeature] | None,
            int | None,
            FireSourceDiagnostics | None,
        ]:
            url = (
                "https://firms.modaps.eosdis.nasa.gov/api/area/csv/"
                f"{encoded_key}/{source}/{area}/{FIRMS_DAY_RANGE}"
            )
            try:
                response = await client.get(url)
            except httpx.TimeoutException:
                return source, None, 504, None
            except httpx.RequestError:
                return source, None, 502, None

            if response.status_code != 200:
                return source, None, response.status_code, None
            try:
                parsed_features, csv_rows, skipped_rows = parse_firms_csv(response.text)
                features = filter_fires_to_window(
                    parsed_features,
                    window_start,
                    window_end,
                )
                return (
                    source,
                    features,
                    None,
                    FireSourceDiagnostics(
                        source=source,
                        csv_rows=csv_rows,
                        parsed_rows=len(parsed_features),
                        skipped_rows=skipped_rows,
                        in_window_rows=len(features),
                    ),
                )
            except ValueError:
                return source, None, 502, None

        source_results = await asyncio.gather(
            *(fetch_source(source) for source in FIRMS_SOURCES)
        )

    successful_results = [
        result for result in source_results if result[1] is not None
    ]
    failed_sources = [
        result[0] for result in source_results if result[1] is None
    ]
    if not successful_results:
        status_codes = [result[2] for result in source_results]
        if 429 in status_codes:
            raise HTTPException(
                status_code=429,
                detail="NASA FIRMS transaction limit reached. Try again later.",
            )
        if 504 in status_codes:
            raise HTTPException(
                status_code=504,
                detail="NASA FIRMS did not respond within 20 seconds.",
            )
        raise HTTPException(
            status_code=502,
            detail="NASA FIRMS requests failed for all VIIRS sources.",
        )

    features_by_id = {
        feature.id: feature
        for _, source_features, _, _ in successful_results
        for feature in source_features or []
    }
    features = list(features_by_id.values())
    total_detections = len(features)
    source_diagnostics = [
        diagnostics
        for _, _, _, diagnostics in successful_results
        if diagnostics is not None
    ]
    return FireFeatureCollection(
        metadata=FireMetadata(
            sources=[result[0] for result in successful_results],
            failed_sources=failed_sources,
            source_diagnostics=source_diagnostics,
            retrieved_at=window_end.replace(microsecond=0),
            total_detections=total_detections,
            returned_detections=total_detections,
            disclaimer=FIRMS_DISCLAIMER,
        ),
        features=features,
    )


@app.get("/api/v1/risk", response_model=RiskFeatureCollection)
def get_risk_forecast(
    day_offset: int = Query(default=0, ge=0, le=4),
    west: float = Query(default=-180, ge=-180, le=180),
    south: float = Query(default=-90, ge=-90, le=90),
    east: float = Query(default=180, ge=-180, le=180),
    north: float = Query(default=90, ge=-90, le=90),
) -> RiskFeatureCollection:
    if west >= east or south >= north:
        raise HTTPException(
            status_code=422,
            detail="Bounds must have west < east and south < north.",
        )

    generated_at = datetime.now(timezone.utc).replace(microsecond=0)
    forecast_start = generated_at + timedelta(days=day_offset)
    forecast_end = forecast_start + timedelta(days=1)
    model_metadata = TRAINED_MODEL.metadata if TRAINED_MODEL else {}
    return RiskFeatureCollection(
        metadata=RiskMetadata(
            data_status="trained_climatology" if TRAINED_MODEL else "demo",
            score_type=(
                "new_detection_climatology_probability"
                if TRAINED_MODEL
                else "synthetic_demo_index"
            ),
            model_version=(
                str(model_metadata.get("model_version", "unknown"))
                if TRAINED_MODEL
                else "synthetic-demo-v1"
            ),
            trained_through=(
                date.fromisoformat(str(model_metadata["trained_through"]))
                if TRAINED_MODEL and "trained_through" in model_metadata
                else None
            ),
            validation_brier_score=(
                float(model_metadata["validation_brier_score"])
                if TRAINED_MODEL and "validation_brier_score" in model_metadata
                else None
            ),
            generated_at=generated_at,
            forecast_start=forecast_start,
            forecast_end=forecast_end,
            day_offset=day_offset,
            grid_resolution_degrees=GRID_RESOLUTION_DEGREES,
            target_definition=TARGET_DEFINITION,
            disclaimer=MODEL_DISCLAIMER if TRAINED_MODEL else DEMO_DISCLAIMER,
        ),
        features=_build_features(
            west,
            south,
            east,
            north,
            day_offset,
            forecast_start.date(),
            TRAINED_MODEL,
        ),
    )