from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from math import cos, pi, radians, sin
from pathlib import Path
from typing import Literal, Sequence

import torch
from torch import nn

GRID_RESOLUTION_DEGREES = 1
LATITUDE_CELL_COUNT = 180 // GRID_RESOLUTION_DEGREES
LONGITUDE_CELL_COUNT = 360 // GRID_RESOLUTION_DEGREES
FEATURE_COUNT = 5
MODEL_VERSION = "firms-detection-climatology-v1"
MODEL_PATH = Path(__file__).resolve().parents[1] / "models" / "firms_detection_probability.pt"
TARGET_DEFINITION = (
    "Probability of at least one nominal- or high-confidence VIIRS detection "
    "in a fixed 1-degree cell after more than 7 days without a detection "
    "in that same cell."
)
MODEL_DISCLAIMER = (
    "Experimental historical detection climatology based on location and "
    "seasonality only. It does not use weather forecasts and is not an official "
    "warning or basis for safety decisions."
)
DEMO_DISCLAIMER = (
    "Synthetic demo values only. This is not a real forecast, official warning, "
    "or basis for safety decisions."
)


class FireDetectionModel(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.network = nn.Sequential(
            nn.Linear(FEATURE_COUNT, 32),
            nn.ReLU(),
            nn.Linear(32, 16),
            nn.ReLU(),
            nn.Linear(16, 1),
        )

    def forward(self, features: torch.Tensor) -> torch.Tensor:
        return self.network(features).squeeze(-1)


@dataclass(frozen=True)
class TrainedFireModel:
    model: FireDetectionModel
    metadata: dict[str, int | float | str]


def feature_vector(latitude: float, longitude: float, valid_date: date) -> list[float]:
    longitude_radians = radians(longitude)
    day_angle = 2 * pi * (valid_date.timetuple().tm_yday - 1) / 365.2425
    return [
        latitude / 90,
        sin(longitude_radians),
        cos(longitude_radians),
        sin(day_angle),
        cos(day_angle),
    ]


def cell_center(cell_id: int, resolution: int = GRID_RESOLUTION_DEGREES) -> tuple[float, float]:
    longitude_count = 360 // resolution
    latitude_index, longitude_index = divmod(cell_id, longitude_count)
    latitude = -90 + (latitude_index + 0.5) * resolution
    longitude = -180 + (longitude_index + 0.5) * resolution
    return latitude, longitude


def load_trained_model(path: Path = MODEL_PATH) -> TrainedFireModel | None:
    if not path.exists():
        return None

    checkpoint = torch.load(path, map_location="cpu", weights_only=True)
    if checkpoint.get("model_version") != MODEL_VERSION:
        raise ValueError(f"Unsupported risk model checkpoint: {path}")

    model = FireDetectionModel()
    model.load_state_dict(checkpoint["state_dict"])
    model.eval()
    return TrainedFireModel(model=model, metadata=checkpoint["metadata"])


def predict_probabilities(
    artifact: TrainedFireModel,
    centers: Sequence[tuple[float, float]],
    valid_date: date,
    batch_size: int = 8192,
) -> list[float]:
    probabilities: list[float] = []
    with torch.inference_mode():
        for start in range(0, len(centers), batch_size):
            batch_centers = centers[start : start + batch_size]
            features = torch.tensor(
                [
                    feature_vector(latitude, longitude, valid_date)
                    for latitude, longitude in batch_centers
                ],
                dtype=torch.float32,
            )
            batch_probabilities = torch.sigmoid(artifact.model(features))
            probabilities.extend(float(value) for value in batch_probabilities)
    return probabilities


def demo_risk_score(latitude: float, longitude: float, day_offset: int) -> int:
    """Return deterministic placeholder values for developing the risk-map UI."""
    latitude_wave = sin(radians(latitude * 2 + day_offset * 17))
    longitude_wave = cos(radians(longitude + day_offset * 23))
    return round(((latitude_wave + longitude_wave + 2) / 4) * 100)


def risk_level(probability: float) -> Literal["low", "moderate", "high", "extreme"]:
    if probability < 0.01:
        return "low"
    if probability < 0.05:
        return "moderate"
    if probability < 0.2:
        return "high"
    return "extreme"
