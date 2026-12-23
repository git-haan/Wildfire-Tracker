import asyncio
import csv
import io
import os
from datetime import datetime, timedelta, timezone
from math import floor
from pathlib import Path
from urllib.parse import quote

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from app.model import demo_risk_score, risk_level
from app.schemas import (
    FireFeature,
    FireFeatureCollection,
    FireGeometry,
    FireMetadata,
    FireProperties,
    RiskFeature,
    RiskFeatureCollection,
    RiskGeometry,
    RiskMetadata,
    RiskProperties,
)

load_dotenv(Path(__file__).resolve().parents[2] / ".env.local")

GRID_RESOLUTION_DEGREES = 15
FIRMS_SOURCES = (
    "VIIRS_NOAA20_NRT",
    "VIIRS_NOAA21_NRT",
    "VIIRS_SNPP_NRT",
)
FIRMS_DAY_RANGE = 1
FIRMS_DISCLAIMER = (
    "Satellite thermal detections indicate observed heat, not a confirmed fire "
    "perimeter or a forecast. Detection times and coverage vary by satellite pass."
)
DISCLAIMER = (
    "Synthetic demo values only. This is not a real forecast, official warning, "
    "or basis for safety decisions."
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
) -> list[RiskFeature]:
    features = []
    longitude = floor(west / GRID_RESOLUTION_DEGREES) * GRID_RESOLUTION_DEGREES

    while longitude < east:
        cell_west = max(longitude, west)
        cell_east = min(longitude + GRID_RESOLUTION_DEGREES, east)
        latitude = floor(south / GRID_RESOLUTION_DEGREES) * GRID_RESOLUTION_DEGREES

        while latitude < north:
            cell_south = max(latitude, south)
            cell_north = min(latitude + GRID_RESOLUTION_DEGREES, north)
            center_latitude = (cell_south + cell_north) / 2
            center_longitude = (cell_west + cell_east) / 2
            score = demo_risk_score(center_latitude, center_longitude, day_offset)
            ring = [
                [cell_west, cell_south],
                [cell_east, cell_south],
                [cell_east, cell_north],
                [cell_west, cell_north],
                [cell_west, cell_south],
            ]
            features.append(
                RiskFeature(
                    id=f"{longitude}:{latitude}",
                    geometry=RiskGeometry(coordinates=[ring]),
                    properties=RiskProperties(
                        risk_score=score,
                        risk_level=risk_level(score),
                        day_offset=day_offset,
                    ),
                )
            )
            latitude += GRID_RESOLUTION_DEGREES

        longitude += GRID_RESOLUTION_DEGREES

    return features


@app.get("/api/v1/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def parse_firms_csv(csv_text: str) -> list[FireFeature]:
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
    for row in reader:
        try:
            latitude = float(row["latitude"])
            longitude = float(row["longitude"])
            brightness = float(row["bright_ti4"])
            frp = float(row["frp"])
            if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                continue
            observed_at = datetime.strptime(
                f"{row['acq_date']} {str(row['acq_time']).zfill(4)}",
                "%Y-%m-%d %H%M",
            ).replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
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
    return features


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
    async with httpx.AsyncClient(timeout=20) as client:
        async def fetch_source(
            source: str,
        ) -> tuple[str, list[FireFeature] | None, int | None]:
            url = (
                "https://firms.modaps.eosdis.nasa.gov/api/area/csv/"
                f"{encoded_key}/{source}/{area}/{FIRMS_DAY_RANGE}"
            )
            try:
                response = await client.get(url)
            except httpx.TimeoutException:
                return source, None, 504
            except httpx.RequestError:
                return source, None, 502

            if response.status_code != 200:
                return source, None, response.status_code
            try:
                return source, parse_firms_csv(response.text), None
            except ValueError:
                return source, None, 502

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
        for _, source_features, _ in successful_results
        for feature in source_features or []
    }
    features = list(features_by_id.values())
    total_detections = len(features)
    return FireFeatureCollection(
        metadata=FireMetadata(
            sources=[result[0] for result in successful_results],
            failed_sources=failed_sources,
            retrieved_at=datetime.now(timezone.utc).replace(microsecond=0),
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
    return RiskFeatureCollection(
        metadata=RiskMetadata(
            generated_at=generated_at,
            forecast_start=forecast_start,
            forecast_end=forecast_end,
            day_offset=day_offset,
            grid_resolution_degrees=GRID_RESOLUTION_DEGREES,
            disclaimer=DISCLAIMER,
        ),
        features=_build_features(west, south, east, north, day_offset),
    )