import csv
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from app.model import (
    FireDetectionModel,
    TrainedFireModel,
    feature_vector,
    load_trained_model,
    predict_probabilities,
)
from app.train_model import (
    _cell_id,
    build_training_samples,
    find_new_detection_cells,
    read_detection_days,
    train_model,
)


class TrainingPipelineTests(unittest.TestCase):
    def test_cells_are_stable_across_longitude_wrap(self) -> None:
        self.assertEqual(_cell_id(0.5, -179.5), _cell_id(0.5, 180))

    def test_archive_csv_is_parsed_and_low_confidence_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "VIIRS_SNPP_SP_Global.csv"
            with path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=["latitude", "longitude", "acq_date", "confidence"],
                )
                writer.writeheader()
                writer.writerow(
                    {
                        "latitude": "10.5",
                        "longitude": "20.5",
                        "acq_date": "2021-01-01",
                        "confidence": "n",
                    }
                )
                writer.writerow(
                    {
                        "latitude": "11.5",
                        "longitude": "21.5",
                        "acq_date": "2021-01-01",
                        "confidence": "l",
                    }
                )

            result = read_detection_days(path)

        self.assertEqual(result, {date(2021, 1, 1): {_cell_id(10.5, 20.5)}})

    def test_new_event_requires_more_than_seven_quiet_days(self) -> None:
        cell = _cell_id(10.5, 20.5)
        detections = {
            date(2021, 1, 1): {cell},
            date(2021, 1, 8): {cell},
            date(2021, 1, 16): {cell},
        }

        events = find_new_detection_cells(detections)

        self.assertEqual(events, {date(2021, 1, 16): {cell}})

    def test_training_samples_include_weighted_negatives(self) -> None:
        cell = _cell_id(10.5, 20.5)
        detections = {
            date(2021, 1, 1): {cell},
            date(2021, 1, 9): {cell},
        }

        training, validation = build_training_samples(
            detections,
            validation_start=date(2021, 1, 10),
        )

        self.assertEqual(training.positive_events, 1)
        self.assertEqual(training.row_count, 257)
        self.assertEqual(validation.row_count, 0)
        features, labels, weights = training.tensors()
        self.assertEqual(tuple(features.shape), (257, 5))
        self.assertEqual(float(labels.sum()), 1)
        self.assertGreater(float(weights[1]), 1)

    def test_model_inference_returns_probability_per_cell(self) -> None:
        artifact = TrainedFireModel(
            model=FireDetectionModel(),
            metadata={"model_version": "test"},
        )

        probabilities = predict_probabilities(
            artifact,
            [(10.5, 20.5), (-10.5, -20.5)],
            date(2021, 7, 1),
        )

        self.assertEqual(len(probabilities), 2)
        self.assertTrue(all(0 <= probability <= 1 for probability in probabilities))
        self.assertEqual(len(feature_vector(10.5, 20.5, date(2021, 7, 1))), 5)

    def test_training_saves_a_loadable_checkpoint(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            input_path = root / "detections.csv"
            checkpoint_path = root / "model.pt"
            first_date = date(2019, 1, 1)
            last_date = date(2022, 1, 1)
            with input_path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=["latitude", "longitude", "acq_date", "confidence"],
                )
                writer.writeheader()
                for observed_date in (first_date, first_date + timedelta(days=8), last_date):
                    writer.writerow(
                        {
                            "latitude": "10.5",
                            "longitude": "20.5",
                            "acq_date": observed_date.isoformat(),
                            "confidence": "n",
                        }
                    )

            metadata = train_model(
                input_path,
                output_path=checkpoint_path,
                epochs=1,
                batch_size=65536,
            )
            loaded_model = load_trained_model(checkpoint_path)

        self.assertIsNotNone(loaded_model)
        self.assertEqual(metadata["model_version"], "firms-detection-climatology-v1")
        self.assertGreater(
            metadata["validation_baseline_brier_score"],
            0,
        )
        self.assertEqual(loaded_model.metadata, metadata)


if __name__ == "__main__":
    unittest.main()
