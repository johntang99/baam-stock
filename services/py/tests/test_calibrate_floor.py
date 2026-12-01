"""OQ-83: the calibrator's probability floor. New models store it; older artifacts (no floor) behave as before."""

import numpy as np

from sr.train.calibrate import Calibrator


def _data() -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(1)
    p = rng.dirichlet([2, 2, 2], size=400)
    y = np.where(p[:, 0] > 0.5, 0, rng.integers(1, 3, size=400))  # class 0 only when its raw p is high
    return p, y


def test_floor_keeps_every_class_above_it_and_rows_sum_to_one() -> None:
    p, y = _data()
    bare = Calibrator.fit(p, y, 300)
    assert bare.transform(p).min() == 0.0  # isotonic steps reach 0 without a floor
    c = Calibrator.fit(p, y, 300, floor=0.01)
    q = c.transform(p)
    assert q.min() >= 0.01 / (1 + 3 * 0.01) - 1e-12 and np.allclose(q.sum(axis=1), 1.0)


def test_artifacts_round_trip_and_old_ones_are_unchanged() -> None:
    p, y = _data()
    c = Calibrator.fit(p, y, 300, floor=0.01)
    assert Calibrator.from_dict(c.to_dict()).floor == 0.01
    old = Calibrator.fit(p, y, 300).to_dict()
    assert "floor" not in old  # artifacts written before OQ-83 have no floor ...
    assert np.array_equal(
        Calibrator.from_dict(old).transform(p), Calibrator.fit(p, y, 300).transform(p)
    )  # ... and stay as they were
