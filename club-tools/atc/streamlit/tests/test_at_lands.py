"""at_lands: turning ATC's answers into parcels, on invented rings and invented answers (no network)."""
import pytest
from shapely.geometry import shape

import at_lands

SQUARE_CW = [[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]]          # Esri's outer-ring direction
SQUARE_CCW = SQUARE_CW[::-1]                                   # Esri's hole direction
INNER_CCW = [[0.4, 0.4], [0.6, 0.4], [0.6, 0.6], [0.4, 0.6], [0.4, 0.4]]


def test_a_clockwise_ring_with_a_counter_clockwise_one_inside_is_a_parcel_with_a_hole():
    g = shape(at_lands._polygon([SQUARE_CW, INNER_CCW]))
    assert g.area == pytest.approx(1 - 0.04)


def test_a_parcel_whose_only_ring_is_counter_clockwise_is_its_outline_not_nothing():
    g = shape(at_lands._polygon([SQUARE_CCW]))
    assert not g.is_empty and g.area == pytest.approx(1.0)
