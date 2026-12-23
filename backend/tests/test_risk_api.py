import unittest
from datetime import date, timedelta
from unittest.mock import patch

from app.main import _build_features, get_risk_forecast, parse_firms_csv
from app.model import FireDetectionModel, TrainedFireModel


class RiskApiTests(unittest.TestCase):
    def test_grid_cells_are_static_one_degree_polygons(self) -> None:
        features = _build_features(-1, 0, 1, 1, day_offset=0)

        self.assertEqual(len(features), 2)
        self.assertEqual(features[0].id, "90:179")
        self.assertEqual(
            features[0].geometry.coordinates[0],
            [[-1, 0], [0, 0], [0, 1], [-1, 1], [-1, 0]],
        )
        self.assertEqual(features[1].id, "90:180")

    def test_zoomed_area_returns_full_cell_boundaries(self) -> None:
        wide_view = _build_features(0.05, 0.1, 0.8, 0.8, day_offset=0)
        zoomed_view = _build_features(0.1, 0.3, 0.9, 0.9, day_offset=0)

        self.assertEqual(len(wide_view), 1)
        self.assertEqual(wide_view[0].id, zoomed_view[0].id)
        self.assertEqual(
            wide_view[0].geometry.coordinates[0],
            [[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]],
        )

    def test_forecast_window_and_demo_metadata_are_returned(self) -> None:
        with patch("app.main.TRAINED_MODEL", None):
            result = get_risk_forecast(
                day_offset=4,
                west=-20,
                south=-10,
                east=20,
                north=10,
            )

        self.assertEqual(result.metadata.day_offset, 4)
        self.assertEqual(
            result.metadata.forecast_end - result.metadata.forecast_start,
            timedelta(days=1),
        )
        self.assertEqual(result.metadata.data_status, "demo")
        self.assertEqual(result.metadata.grid_resolution_degrees, 1)
        self.assertTrue(all(feature.properties.is_demo for feature in result.features))
        self.assertTrue(
            all(
                feature.properties.probability
                == feature.properties.risk_score / 100
                for feature in result.features
            )
        )
        self.assertTrue(
            all(feature.properties.day_offset == 4 for feature in result.features)
        )

    def test_trained_model_metadata_and_probabilities_are_served(self) -> None:
        artifact = TrainedFireModel(
            model=FireDetectionModel(),
            metadata={
                "model_version": "firms-detection-climatology-v1",
                "trained_through": "2024-12-31",
                "validation_brier_score": 0.02,
            },
        )
        with patch("app.main.TRAINED_MODEL", artifact):
            result = get_risk_forecast(
                day_offset=0,
                west=0.1,
                south=0.1,
                east=0.9,
                north=0.9,
            )

        self.assertEqual(result.metadata.data_status, "trained_climatology")
        self.assertEqual(result.metadata.trained_through, date(2024, 12, 31))
        self.assertEqual(result.metadata.validation_brier_score, 0.02)
        self.assertEqual(len(result.features), 1)
        self.assertFalse(result.features[0].properties.is_demo)
        self.assertGreaterEqual(result.features[0].properties.probability, 0)
        self.assertLessEqual(result.features[0].properties.probability, 1)

    def test_requested_area_keeps_intersecting_cell_whole(self) -> None:
        features = _build_features(-6.7, 2.2, -6.2, 2.8, day_offset=2)

        self.assertEqual(len(features), 1)
        ring = features[0].geometry.coordinates[0]
        self.assertEqual(features[0].id, "92:173")
        self.assertEqual(ring[0], [-7, 2])
        self.assertEqual(ring[2], [-6, 3])

    def test_firms_csv_is_converted_to_geojson_with_utc_observation_time(self) -> None:
        csv_text = (
            "latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,"
            "satellite,instrument,confidence,version,bright_ti5,frp,daynight\n"
            "34.5,-117.2,320.4,0.5,0.6,2026-12-23,123,N,VIIRS,n,2.0,290.1,14.7,D\n"
        )

        features = parse_firms_csv(csv_text)

        self.assertEqual(len(features), 1)
        self.assertEqual(features[0].geometry.coordinates, [-117.2, 34.5])
        self.assertEqual(
            features[0].properties.observed_at.isoformat(),
            "2026-12-23T01:23:00+00:00",
        )
        self.assertEqual(features[0].properties.fire_radiative_power_mw, 14.7)

    def test_firms_parser_rejects_unexpected_csv_columns(self) -> None:
        with self.assertRaisesRegex(ValueError, "unexpected CSV format"):
            parse_firms_csv("not,a,firms,response\n1,2,3,4\n")

    def test_firms_parser_keeps_all_detection_rows(self) -> None:
        header = (
            "latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,"
            "satellite,instrument,confidence,version,bright_ti5,frp,daynight"
        )
        rows = [
            f"34,{-120 + index / 10000},320,0.5,0.6,2026-12-23,123,"
            f"N,VIIRS,n,2.0,290,14.7,D"
            for index in range(2001)
        ]

        features = parse_firms_csv("\n".join([header, *rows]))

        self.assertEqual(len(features), 2001)


if __name__ == "__main__":
    unittest.main()
