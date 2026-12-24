from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field


RiskLevel = Literal["low", "moderate", "high", "extreme"]


class RiskProperties(BaseModel):
    risk_score: int = Field(ge=0, le=100)
    probability: float = Field(ge=0, le=1)
    risk_level: RiskLevel
    day_offset: int = Field(ge=0, le=4)
    is_demo: bool = True


class RiskGeometry(BaseModel):
    type: Literal["Polygon"] = "Polygon"
    coordinates: list[list[list[float]]]


class RiskFeature(BaseModel):
    type: Literal["Feature"] = "Feature"
    id: str
    geometry: RiskGeometry
    properties: RiskProperties


class RiskMetadata(BaseModel):
    data_status: Literal["demo", "trained_climatology"] = "demo"
    score_type: str = "synthetic_demo_index"
    model_version: str
    trained_through: date | None = None
    validation_brier_score: float | None = None
    generated_at: datetime
    forecast_start: datetime
    forecast_end: datetime
    day_offset: int = Field(ge=0, le=4)
    grid_resolution_degrees: int = 1
    target_definition: str
    disclaimer: str


class RiskFeatureCollection(BaseModel):
    type: Literal["FeatureCollection"] = "FeatureCollection"
    metadata: RiskMetadata
    features: list[RiskFeature]


class FireProperties(BaseModel):
    observed_at: datetime
    brightness_kelvin: float
    confidence: str
    fire_radiative_power_mw: float
    satellite: str
    daynight: str


class FireSourceDiagnostics(BaseModel):
    source: str
    csv_rows: int
    parsed_rows: int
    skipped_rows: int
    in_window_rows: int


class FireGeometry(BaseModel):
    type: Literal["Point"] = "Point"
    coordinates: list[float]


class FireFeature(BaseModel):
    type: Literal["Feature"] = "Feature"
    id: str
    geometry: FireGeometry
    properties: FireProperties


class FireMetadata(BaseModel):
    sources: list[str]
    failed_sources: list[str]
    source_diagnostics: list[FireSourceDiagnostics]
    retrieved_at: datetime
    total_detections: int
    returned_detections: int
    disclaimer: str


class FireFeatureCollection(BaseModel):
    type: Literal["FeatureCollection"] = "FeatureCollection"
    metadata: FireMetadata
    features: list[FireFeature]
