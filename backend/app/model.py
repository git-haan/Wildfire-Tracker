from math import cos, radians, sin
from typing import Literal


def demo_risk_score(latitude: float, longitude: float, day_offset: int) -> int:
    """Return deterministic placeholder values for developing the risk-map UI."""
    latitude_wave = sin(radians(latitude * 2 + day_offset * 17))
    longitude_wave = cos(radians(longitude + day_offset * 23))
    return round(((latitude_wave + longitude_wave + 2) / 4) * 100)


def risk_level(score: int) -> Literal["low", "moderate", "high", "extreme"]:
    if score < 25:
        return "low"
    if score < 50:
        return "moderate"
    if score < 75:
        return "high"
    return "extreme"