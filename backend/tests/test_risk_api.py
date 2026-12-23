import unittest
from datetime import timedelta

from app.main import _build_features, get_risk_forecast, parse_firms_csv


class RiskApiTests(unittest.TestCase):
    def test_global_grid_has_coarse_cells(self) -> None:
        features = _build_features(-180, -90, 180, 90, day_offset=0)

        self.assertEqual(len(features), 288)
        self.assertEqual(features[0].geometry.coordinates[0][0], [-180, -90])
        self.assertEqual(features[-1].geometry.coordinates[0][2], [180, 90])

    def test_forecast_window_and_demo_metadata_are_returned(self) -> None:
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
        self.assertTrue(all(feature.properties.is_demo for feature in result.features))
        self.assertTrue(
            all(feature.properties.day_offset == 4 for feature in result.features)
        )

    def test_requested_area_clips_cells_to_bounds(self) -> None:
        features = _build_features(-7, 2, -2, 13, day_offset=2)

        self.assertEqual(len(features), 1)
        ring = features[0].geometry.coordinates[0]
        self.assertEqual(ring[0], [-7, 2])
        self.assertEqual(ring[2], [-2, 13])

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
