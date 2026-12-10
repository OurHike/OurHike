"""at_lands: turning ATC's answers into parcels, on invented rings and invented answers (no network)."""
import numpy as np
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


class ShortRoute:
    """One mile of invented trail: all fetch() asks of a geo.Route."""
    lo, hi = 0.0, 1.0

    def points(self, miles):
        return np.asarray(miles, float), np.zeros(len(miles))


def _server(cut_short):
    """Stands in for at_lands._request: pass 1 finds two parcels, pass 2 returns them, flagged cut short or not."""
    def request(path, params, timeout=120, tries=4):
        if params.get('returnIdsOnly'):
            return {'objectIds': [1, 2]}
        feats = [{'attributes': {'FID': i, 'ADMIN': 'INVENTED MANAGER'}, 'geometry': {'rings': [SQUARE_CW]}}
                 for i in (1, 2)]
        return {'features': feats, **({'exceededTransferLimit': True} if cut_short else {})}
    return request


def test_fetch_returns_every_parcel_of_a_whole_answer(monkeypatch):
    monkeypatch.setattr(at_lands, '_request', _server(cut_short=False))
    assert [f['properties']['FID'] for f in at_lands.fetch(ShortRoute())['features']] == [1, 2]


def test_fetch_refuses_an_answer_the_server_cut_short(monkeypatch):
    monkeypatch.setattr(at_lands, '_request', _server(cut_short=True))
    with pytest.raises(RuntimeError, match='part of a batch'):
        at_lands.fetch(ShortRoute())
