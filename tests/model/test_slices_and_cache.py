# SPDX-License-Identifier: Apache-2.0
import numpy as np
import pytest

from fakes import small_demo
from pet_projection_data_visualization.model import ProjDataset, Selection, SliceImage, SliceMode, compute_stats
from pet_projection_data_visualization.model.cache import ByteBudget, LRUCache


def image(rows=4, cols=6, row0=0, col0=-3):
    return SliceImage(np.arange(rows * cols, dtype=np.float32).reshape(rows, cols), "view", "tangential", row0, col0)


def test_compute_stats_known_values():
    s = compute_stats(np.array([[0.0, 2.0], [0.0, 4.0]]))
    assert (s.minimum, s.maximum, s.mean, s.total, s.nonzero_fraction) == (0.0, 4.0, 1.5, 6.0, 0.5)
    assert s.std == pytest.approx(np.std([0, 2, 0, 4]))


def test_compute_stats_rejects_empty_and_uses_float64():
    with pytest.raises(ValueError, match="empty slice"):
        compute_stats(np.empty((0, 3)))
    big = np.full((1000, 1000), 16777217.0, dtype=np.float32)  # not representable summing in float32
    assert compute_stats(big).total == pytest.approx(big.size * float(big[0, 0]))


def _stats_the_long_way(data: np.ndarray) -> tuple[float, ...]:
    finite = np.asarray(data, dtype=np.float64)
    finite = finite[np.isfinite(finite)]
    return (
        float(finite.min()),
        float(finite.max()),
        float(finite.mean()),
        float(finite.std()),
        float(finite.sum()),
        float(np.count_nonzero(finite)) / finite.size,
        data.size - finite.size,
    )


def test_compute_stats_are_numpys_own_to_the_last_digit_with_and_without_values_that_are_not_numbers():
    """The fast way (no search for NaN and infinity when the sum is finite, the sum used again for the mean and
    the standard deviation) must give exactly what the plain numpy calls give (docs/UPDATE_SPEED.md)."""
    rng = np.random.default_rng(7)
    for case in range(200):
        scale = 10.0 ** rng.integers(-5, 8)
        data = rng.normal(0, scale, (rng.integers(1, 40), rng.integers(1, 40))).astype(
            (np.float32, np.float64)[case % 2]
        )
        if case % 4 == 0:
            data[rng.integers(data.shape[0]), rng.integers(data.shape[1])] = rng.choice([np.nan, np.inf, -np.inf])
        if case % 5 == 0:
            data = data.T  # not laid out row by row in memory
        if case % 7 == 0:
            data = data[::2, ::3]  # not in one piece
        s = compute_stats(data)
        got = (s.minimum, s.maximum, s.mean, s.std, s.total, s.nonzero_fraction, s.nonfinite)
        assert got == _stats_the_long_way(data), case


def test_compute_stats_of_finite_values_whose_sum_is_not_finite():
    huge = np.full((4, 4), 1e308)  # every value is finite, their sum is not
    with np.errstate(over="ignore", invalid="ignore"):
        s = compute_stats(huge)
        assert (s.minimum, s.maximum, s.nonfinite, s.total) == (1e308, 1e308, 0, float("inf"))
        assert (s.mean, s.nonzero_fraction) == (float("inf"), 1.0)
    nothing = compute_stats(np.array([[np.nan, np.inf]]))
    assert nothing.nonfinite == 2 and nothing.total == 0.0 and np.isnan(nothing.mean)


def test_value_at_bounds():
    img = image()
    assert img.value_at(0, 0) == 0.0 and img.value_at(3, 5) == 23.0
    for r, c in [(-1, 0), (0, -1), (4, 0), (0, 6)]:
        assert img.value_at(r, c) is None


def test_pixel_from_axes_roundtrips_pixel_centres():
    img = image(row0=2, col0=-3)
    for row in range(4):
        for col in range(6):
            x, y = img.col_origin + col, img.row_origin + row  # integer axis value = pixel centre
            assert img.pixel_from_axes(x, y) == (row, col)
            assert img.pixel_from_axes(x + 0.49, y - 0.49) == (row, col)  # anywhere inside the pixel


def test_pixel_from_axes_outside_is_outside():
    img = image()
    row, col = img.pixel_from_axes(-100, -100)
    assert img.value_at(row, col) is None


def test_less_than_a_pixel_outside_the_image_is_outside():
    img = image(rows=4, cols=6, row0=2, col0=-3)  # covers x from -3.5 to 2.5 and y from 1.5 to 5.5
    assert img.pixel_from_axes(-3.6, 3) == (1, -1)
    assert img.pixel_from_axes(2.6, 3) == (1, 6)
    assert img.pixel_from_axes(0, 1.4) == (-1, 3)
    assert img.pixel_from_axes(0, 5.6) == (4, 3)


def test_lru_evicts_least_recently_used():
    c = LRUCache(2)
    c.put("a", 1)
    c.put("b", 2)
    assert c.get("a") == 1  # touch a, so b is now oldest
    c.put("c", 3)
    assert "b" not in c and "a" in c and "c" in c and len(c) == 2
    assert c.get("missing") is None
    c.clear()
    assert len(c) == 0


def test_lru_rejects_zero_size():
    with pytest.raises(ValueError, match="maxsize"):
        LRUCache(0)


def test_stats_ignore_non_finite_values_without_warnings():
    import warnings

    d = np.array([[1.0, np.nan], [np.inf, 3.0]])
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        s = compute_stats(d)
    assert (s.minimum, s.maximum, s.mean, s.total) == (1.0, 3.0, 2.0, 4.0)
    allbad = compute_stats(np.full((2, 2), np.nan))
    assert np.isnan(allbad.minimum) and allbad.total == 0.0 and allbad.nonzero_fraction == 0.0


@pytest.mark.parametrize(
    ("values", "count"),
    [
        ([0.0, 2.0], 0),
        ([np.nan, 2.0], 1),
        ([np.inf, -np.inf, 2.0], 2),
        ([np.nan, np.inf, 0.0, 2.0], 2),
        ([np.nan, np.inf, -np.inf], 3),
    ],
)
def test_stats_count_the_values_that_are_not_finite(values, count):
    assert compute_stats(np.array([values])).nonfinite == count


def test_the_nonzero_fraction_is_of_the_finite_values_like_the_other_statistics():
    assert compute_stats(np.array([[np.nan, np.inf, 0.0, 2.0]])).nonzero_fraction == 0.5


def test_finite_range():
    from pet_projection_data_visualization.model import finite_range

    assert finite_range(np.array([np.nan, 2.0, np.inf, -1.0])) == (-1.0, 2.0)
    assert finite_range(np.array([np.nan, np.inf])) is None


@pytest.mark.parametrize("mode", list(SliceMode))
def test_the_slices_per_tof_bin_do_not_hold_every_segment_in_memory(mode):
    import gc
    import weakref

    alive: list = []
    most = [0]
    inner = small_demo()

    class Watched(np.ndarray):
        pass

    class Source:
        info = inner.info

        def get_segment(self, segment, tof_bin):
            gc.collect()
            most[0] = max(most[0], sum(ref() is not None for ref in alive))
            data = np.array(inner.get_segment(segment, tof_bin)).view(Watched)
            alive.append(weakref.ref(data))
            return data

    dataset = ProjDataset(Source(), cache_bytes=1)
    sel = Selection.initial(dataset.info).with_slice_mode(mode)
    assert len(dataset.tof_slices(sel, dataset.slice(sel))) == inner.info.num_tof_bins
    assert most[0] <= 2


@pytest.mark.parametrize("max_bytes", [None, 1000])
def test_drop_unpinned_keeps_only_the_pinned_entry_of_each_cache(max_bytes):
    budget = ByteBudget(max_bytes)
    first, second = (LRUCache(budget=budget) for _ in range(2))
    for key in range(3):
        first.put(key, np.zeros(10, np.uint8))
        second.keep_spare(key, np.zeros(10, np.uint8))
    first.pinned = 1
    budget.drop_unpinned()
    assert 1 in first and len(first) == 1 and len(second) == 0
    assert budget.nbytes == 10
