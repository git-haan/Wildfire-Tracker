from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from math import cos, pi, radians, sin
from pathlib import Path
from typing import Literal, Sequence

import numpy as np
from numpy.typing import NDArray

GRID_RESOLUTION_DEGREES = 1
LATITUDE_CELL_COUNT = 180 // GRID_RESOLUTION_DEGREES
LONGITUDE_CELL_COUNT = 360 // GRID_RESOLUTION_DEGREES
FEATURE_COUNT = 5
MODEL_VERSION = "firms-detection-climatology-v2"
MODEL_PATH = Path(__file__).resolve().parents[1] / "models" / "firms_detection_probability.json"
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


@dataclass(frozen=True)
class TrainedFireModel:
    weights: tuple[
        NDArray[np.float32],
        NDArray[np.float32],
        NDArray[np.float32],
    ]
    biases: tuple[
        NDArray[np.float32],
        NDArray[np.float32],
        NDArray[np.float32],
    ]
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

    checkpoint = json.loads(path.read_text(encoding="utf-8"))
    if checkpoint.get("model_version") != MODEL_VERSION:
        raise ValueError(f"Unsupported risk model checkpoint: {path}")

    raw_weights = checkpoint.get("weights")
    raw_biases = checkpoint.get("biases")
    metadata = checkpoint.get("metadata")
    expected_weight_shapes = ((32, FEATURE_COUNT), (16, 32), (1, 16))
    expected_bias_shapes = ((32,), (16,), (1,))
    if (
        not isinstance(raw_weights, list)
        or not isinstance(raw_biases, list)
        or not isinstance(metadata, dict)
        or len(raw_weights) != len(expected_weight_shapes)
        or len(raw_biases) != len(expected_bias_shapes)
    ):
        raise ValueError(f"Invalid risk model checkpoint: {path}")

    weights = tuple(
        np.asarray(values, dtype=np.float32) for values in raw_weights
    )
    biases = tuple(
        np.asarray(values, dtype=np.float32) for values in raw_biases
    )
    if any(
        value.shape != shape or not np.isfinite(value).all()
        for value, shape in zip(weights, expected_weight_shapes)
    ) or any(
        value.shape != shape or not np.isfinite(value).all()
        for value, shape in zip(biases, expected_bias_shapes)
    ):
        raise ValueError(f"Invalid risk model checkpoint: {path}")

    if not all(
        isinstance(value, (int, float, str))
        for value in metadata.values()
    ):
        raise ValueError(f"Invalid risk model metadata: {path}")

    return TrainedFireModel(
        weights=(weights[0], weights[1], weights[2]),
        biases=(biases[0], biases[1], biases[2]),
        metadata=metadata,
    )


def save_model_artifact(
    path: Path,
    weights: Sequence[Sequence[Sequence[float]]],
    biases: Sequence[Sequence[float]],
    metadata: dict[str, int | float | str],
) -> None:
    if len(weights) != 3 or len(biases) != 3:
        raise ValueError("The risk model must contain exactly three dense layers.")

    path.parent.mkdir(parents=True, exist_ok=True)
    checkpoint = {
        "model_version": MODEL_VERSION,
        "weights": weights,
        "biases": biases,
        "metadata": metadata,
    }
    path.write_text(
        json.dumps(checkpoint, separators=(",", ":")),
        encoding="utf-8",
    )


def predict_probabilities(
    artifact: TrainedFireModel,
    centers: Sequence[tuple[float, float]],
    valid_date: date,
    batch_size: int = 8192,
) -> list[float]:
    probabilities: list[float] = []
    for start in range(0, len(centers), batch_size):
        batch_centers = centers[start : start + batch_size]
        features = np.asarray(
            [
                feature_vector(latitude, longitude, valid_date)
                for latitude, longitude in batch_centers
            ],
            dtype=np.float32,
        )
        hidden = np.maximum(
            features @ artifact.weights[0].T + artifact.biases[0],
            0,
        )
        hidden = np.maximum(
            hidden @ artifact.weights[1].T + artifact.biases[1],
            0,
        )
        logits = hidden @ artifact.weights[2].T + artifact.biases[2]
        logits = np.clip(logits.reshape(-1), -80, 80)
        probabilities.extend(
            (1 / (1 + np.exp(-logits))).astype(float).tolist()
        )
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
