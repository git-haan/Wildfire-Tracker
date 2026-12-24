from __future__ import annotations

import argparse
import csv
import random
from array import array
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Iterable

import torch
from torch import nn
from torch.nn import functional as F

from app.model import (
    FEATURE_COUNT,
    GRID_RESOLUTION_DEGREES,
    LATITUDE_CELL_COUNT,
    LONGITUDE_CELL_COUNT,
    MODEL_PATH,
    MODEL_VERSION,
    TARGET_DEFINITION,
    cell_center,
    feature_vector,
    save_model_artifact,
)

QUIET_PERIOD_DAYS = 7
NEGATIVES_PER_POSITIVE = 5
MIN_NEGATIVES_PER_DAY = 256
MAX_NEGATIVES_PER_DAY = 8192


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


@dataclass
class TrainingSamples:
    features: array
    labels: array
    weights: array
    positive_events: int = 0

    @classmethod
    def create(cls) -> TrainingSamples:
        return cls(array("f"), array("f"), array("f"))

    @property
    def row_count(self) -> int:
        return len(self.labels)

    def append(
        self,
        cell_id: int,
        valid_date: date,
        label: float,
        weight: float,
    ) -> None:
        latitude, longitude = cell_center(cell_id)
        self.features.extend(feature_vector(latitude, longitude, valid_date))
        self.labels.append(label)
        self.weights.append(weight)
        if label == 1:
            self.positive_events += 1

    def tensors(self) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        features = torch.frombuffer(self.features, dtype=torch.float32).reshape(
            self.row_count, FEATURE_COUNT
        )
        labels = torch.frombuffer(self.labels, dtype=torch.float32)
        weights = torch.frombuffer(self.weights, dtype=torch.float32)
        return features, labels, weights


def _csv_paths(input_path: Path) -> list[Path]:
    if input_path.is_file():
        return [input_path]
    return sorted(path for path in input_path.glob("*.csv") if path.is_file())


def _cell_id(latitude: float, longitude: float) -> int:
    resolution = GRID_RESOLUTION_DEGREES
    longitude = ((longitude + 180) % 360) - 180
    latitude_index = min(
        LATITUDE_CELL_COUNT - 1,
        max(0, int((latitude + 90) // resolution)),
    )
    longitude_index = min(
        LONGITUDE_CELL_COUNT - 1,
        max(0, int((longitude + 180) // resolution)),
    )
    return latitude_index * LONGITUDE_CELL_COUNT + longitude_index


def read_detection_days(input_path: Path) -> dict[date, set[int]]:
    files = _csv_paths(input_path)
    if not files:
        raise FileNotFoundError(
            f"No FIRMS CSV files found at {input_path}. Download the VIIRS S-NPP "
            "archive and place its CSV file(s) there."
        )

    daily_detections: dict[date, set[int]] = defaultdict(set)
    required_columns = {"latitude", "longitude", "acq_date", "confidence"}
    for path in files:
        with path.open(newline="", encoding="utf-8-sig") as source:
            reader = csv.DictReader(source)
            fieldnames = {
                name.strip().lower(): name
                for name in (reader.fieldnames or [])
                if name and name.strip()
            }
            if not required_columns.issubset(fieldnames):
                raise ValueError(
                    f"{path} must have these FIRMS columns: "
                    f"{', '.join(sorted(required_columns))}."
                )

            for row in reader:
                try:
                    latitude = float(row[fieldnames["latitude"]])
                    longitude = float(row[fieldnames["longitude"]])
                    observed_date = date.fromisoformat(
                        row[fieldnames["acq_date"]].strip()
                    )
                except (AttributeError, TypeError, ValueError):
                    continue
                if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                    continue

                confidence = (row[fieldnames["confidence"]] or "").strip().lower()
                if confidence in {"l", "low"}:
                    continue
                daily_detections[observed_date].add(_cell_id(latitude, longitude))

    if not daily_detections:
        raise ValueError(f"No valid VIIRS detections were found in {input_path}.")
    return dict(daily_detections)


def find_new_detection_cells(
    daily_detections: dict[date, set[int]],
    quiet_period_days: int = QUIET_PERIOD_DAYS,
) -> dict[date, set[int]]:
    first_date = min(daily_detections)
    last_seen: dict[int, date] = {}
    new_events: dict[date, set[int]] = defaultdict(set)
    quiet_period = timedelta(days=quiet_period_days)

    for observed_date in sorted(daily_detections):
        for cell_id in daily_detections[observed_date]:
            previous_date = last_seen.get(cell_id)
            if previous_date is None:
                if observed_date - first_date > quiet_period:
                    new_events[observed_date].add(cell_id)
            elif observed_date - previous_date > quiet_period:
                new_events[observed_date].add(cell_id)
            last_seen[cell_id] = observed_date

    return dict(new_events)


def _sample_negative_cells(
    positive_cells: set[int],
    randomizer: random.Random,
    negative_ratio: int,
    min_negatives: int,
    max_negatives: int,
) -> tuple[list[int], float]:
    total_cells = LATITUDE_CELL_COUNT * LONGITUDE_CELL_COUNT
    negative_population = total_cells - len(positive_cells)
    sample_count = min(
        negative_population,
        max(min_negatives, min(max_negatives, len(positive_cells) * negative_ratio)),
    )
    if sample_count <= 0:
        return [], 0.0

    sampled: set[int] = set()
    while len(sampled) < sample_count:
        cell_id = randomizer.randrange(total_cells)
        if cell_id not in positive_cells:
            sampled.add(cell_id)
    return sorted(sampled), negative_population / sample_count


def build_training_samples(
    daily_detections: dict[date, set[int]],
    validation_start: date,
    quiet_period_days: int = QUIET_PERIOD_DAYS,
    negative_ratio: int = NEGATIVES_PER_POSITIVE,
    min_negatives: int = MIN_NEGATIVES_PER_DAY,
    max_negatives: int = MAX_NEGATIVES_PER_DAY,
    seed: int = 2026,
) -> tuple[TrainingSamples, TrainingSamples]:
    event_cells = find_new_detection_cells(daily_detections, quiet_period_days)
    first_date = min(daily_detections) + timedelta(days=quiet_period_days + 1)
    last_date = max(daily_detections)
    train_samples = TrainingSamples.create()
    validation_samples = TrainingSamples.create()
    randomizer = random.Random(seed)
    valid_date = first_date

    while valid_date <= last_date:
        samples = (
            validation_samples
            if valid_date >= validation_start
            else train_samples
        )
        positive_cells = event_cells.get(valid_date, set())
        for cell_id in sorted(positive_cells):
            samples.append(cell_id, valid_date, 1.0, 1.0)

        negative_cells, negative_weight = _sample_negative_cells(
            positive_cells,
            randomizer,
            negative_ratio,
            min_negatives,
            max_negatives,
        )
        for cell_id in negative_cells:
            samples.append(cell_id, valid_date, 0.0, negative_weight)
        valid_date += timedelta(days=1)

    return train_samples, validation_samples


def _evaluate(
    model: FireDetectionModel,
    samples: TrainingSamples,
    batch_size: int,
) -> float:
    features, labels, weights = samples.tensors()
    total_loss = 0.0
    total_weight = 0.0
    model.eval()
    with torch.inference_mode():
        for start in range(0, samples.row_count, batch_size):
            end = min(start + batch_size, samples.row_count)
            probabilities = torch.sigmoid(model(features[start:end]))
            squared_error = (probabilities - labels[start:end]).square()
            total_loss += float((squared_error * weights[start:end]).sum())
            total_weight += float(weights[start:end].sum())
    return total_loss / total_weight


def _constant_rate_brier_score(samples: TrainingSamples) -> float:
    _, labels, weights = samples.tensors()
    prevalence = float((labels * weights).sum() / weights.sum())
    return float((((labels - prevalence).square()) * weights).sum() / weights.sum())


def train_model(
    input_path: Path,
    output_path: Path = MODEL_PATH,
    epochs: int = 30,
    batch_size: int = 4096,
    seed: int = 2026,
) -> dict[str, int | float | str]:
    torch.manual_seed(seed)
    torch.set_num_threads(max(1, min(4, torch.get_num_threads())))

    daily_detections = read_detection_days(input_path)
    first_date = min(daily_detections)
    last_date = max(daily_detections)
    if (last_date - first_date).days < 730:
        raise ValueError(
            "Training requires at least three calendar years of FIRMS history "
            "so a full year can be held out for validation."
        )

    validation_start = last_date - timedelta(days=365)
    train_samples, validation_samples = build_training_samples(
        daily_detections,
        validation_start=validation_start,
        seed=seed,
    )
    if not train_samples.positive_events or not validation_samples.positive_events:
        raise ValueError(
            "The archive must contain new-detection events in both the training "
            "period and the final validation year."
        )

    train_features, train_labels, train_weights = train_samples.tensors()
    model = FireDetectionModel()
    optimizer = torch.optim.Adam(model.parameters(), lr=0.001)
    best_brier_score = float("inf")
    best_state: dict[str, torch.Tensor] | None = None
    epochs_without_improvement = 0
    baseline_brier_score = _constant_rate_brier_score(validation_samples)

    for _ in range(epochs):
        model.train()
        permutation = torch.randperm(train_samples.row_count)
        for start in range(0, train_samples.row_count, batch_size):
            indices = permutation[start : start + batch_size]
            logits = model(train_features[indices])
            row_losses = F.binary_cross_entropy_with_logits(
                logits,
                train_labels[indices],
                reduction="none",
            )
            loss = (
                row_losses * train_weights[indices]
            ).sum() / train_weights[indices].sum()
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()

        brier_score = _evaluate(model, validation_samples, batch_size)
        if brier_score < best_brier_score:
            best_brier_score = brier_score
            best_state = {
                name: value.detach().clone()
                for name, value in model.state_dict().items()
            }
            epochs_without_improvement = 0
        else:
            epochs_without_improvement += 1
            if epochs_without_improvement >= 5:
                break

    if best_state is None:
        raise RuntimeError("Training did not produce a valid model checkpoint.")
    model.load_state_dict(best_state)

    metadata: dict[str, int | float | str] = {
        "model_version": MODEL_VERSION,
        "grid_resolution_degrees": GRID_RESOLUTION_DEGREES,
        "quiet_period_days": QUIET_PERIOD_DAYS,
        "trained_through": (validation_start - timedelta(days=1)).isoformat(),
        "validation_start": validation_start.isoformat(),
        "validation_brier_score": best_brier_score,
        "validation_baseline_brier_score": baseline_brier_score,
        "training_rows": train_samples.row_count,
        "validation_rows": validation_samples.row_count,
        "training_positive_events": train_samples.positive_events,
        "validation_positive_events": validation_samples.positive_events,
        "target_definition": TARGET_DEFINITION,
    }
    state_dict = model.state_dict()
    save_model_artifact(
        output_path,
        weights=[
            state_dict["network.0.weight"].tolist(),
            state_dict["network.2.weight"].tolist(),
            state_dict["network.4.weight"].tolist(),
        ],
        biases=[
            state_dict["network.0.bias"].tolist(),
            state_dict["network.2.bias"].tolist(),
            state_dict["network.4.bias"].tolist(),
        ],
        metadata=metadata,
    )
    return metadata


def _parse_args(arguments: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Train the global FIRMS new-detection probability model."
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=Path("data/raw/firms"),
        help="A FIRMS CSV file or a directory containing FIRMS CSV files.",
    )
    parser.add_argument("--output", type=Path, default=MODEL_PATH)
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--batch-size", type=int, default=4096)
    parser.add_argument("--seed", type=int, default=2026)
    return parser.parse_args(arguments)


def main(arguments: Iterable[str] | None = None) -> None:
    args = _parse_args(arguments)
    metadata = train_model(
        input_path=args.input,
        output_path=args.output,
        epochs=args.epochs,
        batch_size=args.batch_size,
        seed=args.seed,
    )
    print(f"Saved trained model: {args.output}")
    print(f"Training period ended: {metadata['trained_through']}")
    print(f"Validation Brier score: {metadata['validation_brier_score']:.6f}")
    print(
        "Constant-rate baseline Brier score: "
        f"{metadata['validation_baseline_brier_score']:.6f}"
    )
    print(
        "Validation positive events: "
        f"{metadata['validation_positive_events']:,}"
    )


if __name__ == "__main__":
    main()
