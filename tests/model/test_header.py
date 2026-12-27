# SPDX-License-Identifier: Apache-2.0
"""``values_look_misread``: quiet on anything real, however noisy; True on values no real data has."""

import dataclasses

import numpy as np
import numpy.typing as npt
import pytest

from fakes import small_demo
from pet_projection_data_visualization.model import HeaderReport, ProjDataset, Selection, values_look_misread
from pet_projection_data_visualization.sources import ArraySource

N = 100_000
RNG = np.random.default_rng(0)
PROFILE = np.exp(-(np.linspace(-3, 3, N) ** 2))
COUNTS = RNG.poisson(5 * PROFILE)


def _ratio() -> np.ndarray:
    with np.errstate(all="ignore"):
        return RNG.poisson(0.3, N).astype("f4") / RNG.poisson(0.3, N).astype("f4")


REAL = {
    "few counts": RNG.poisson(0.05, N),
    "counts": COUNTS,
    "many counts": RNG.poisson(1e5 * PROFILE),
    "randoms subtracted": RNG.poisson(3, N) - RNG.poisson(3, N),
    "gaussian noise": RNG.normal(0, 1, N),
    "normalisation factors": RNG.lognormal(0, 0.5, N),
    "normalisation with dead bins": np.where(RNG.random(N) < 0.02, 1e20, 1.0),
    "attenuation factors": np.exp(5 * PROFILE),
    "attenuation survival": np.exp(-12 * PROFILE),
    "scatter with vanishing tails": 1e-3 * PROFILE**20,
    "becquerels": 1e9 * PROFILE,
    "very small units": 1e-12 * COUNTS,
    "ratio with NaN and infinity": _ratio(),
    "all zero": np.zeros(N),
    "all NaN": np.full(N, np.nan),
    "one odd value": np.r_[np.zeros(N), 1e-40],
}


@pytest.mark.parametrize("name", REAL)
def test_real_data_is_never_flagged(name: str):
    assert not values_look_misread(REAL[name].astype(np.float32))


MISREAD = {
    "counts, wrong byte order": COUNTS.astype("<f4").view(">f4"),
    "noise, wrong byte order": RNG.normal(0, 1, N).astype("<f4").view(">f4"),
    "4-byte integers as float": COUNTS.astype("<i4").view("<f4"),
    "2-byte integers as float": COUNTS.astype("<i2").view("<f4"),
    "signed integers as float": (RNG.poisson(3, N) - RNG.poisson(3, N)).astype("<i4").view("<f4"),
}


@pytest.mark.parametrize("name", MISREAD)
def test_misread_values_are_flagged(name: str):
    assert values_look_misread(MISREAD[name].astype(np.float32))


INTEGERS = {name: REAL[name] for name in ("few counts", "counts", "many counts", "randoms subtracted", "all zero")}


@pytest.mark.parametrize("name", INTEGERS)
@pytest.mark.parametrize("size", [2, 4])
def test_real_integers_are_never_flagged(name: str, size: int):
    if size == 4 or INTEGERS[name].max() < 2**15:
        assert not values_look_misread(INTEGERS[name].astype(f"<i{size}").astype(np.float32), size)


def test_one_repeated_integer_is_not_flagged():
    assert not values_look_misread(np.full(N, 65536, dtype=np.float32), 4)


@pytest.mark.parametrize("size", [2, 4])
def test_integers_in_the_wrong_byte_order_are_flagged(size: int):
    assert values_look_misread(COUNTS.astype(f"<i{size}").view(f">i{size}").astype(np.float32), size)


@pytest.mark.parametrize("values", [COUNTS, RNG.normal(0, 1, N), RNG.lognormal(0, 0.5, N)])
def test_floats_read_as_integers_are_flagged(values: np.ndarray):
    assert values_look_misread(values.astype("<f4").view("<i4").astype(np.float32), 4)


def _mix(odd: npt.ArrayLike, share: float, usual: npt.ArrayLike = 1.0) -> np.ndarray:
    """1000 values: ``share`` of them ``odd``, the others ``usual``."""
    return np.where(np.arange(1000) < round(1000 * share), odd, usual).astype(np.float32)


ODD_NUMBERS = 2 * np.arange(1000) + 1  # so that a multiple of 256 is not one of 512 too
SPREAD = np.linspace(-1e7, 1e7, 1000)

# name: values, integer size, are they flagged? Pairs just inside and just outside each limit.
LIMITS = {
    "2 bytes, multiples of 256": (256 * ODD_NUMBERS, 2, True),
    "2 bytes, multiples of 128": (128 * ODD_NUMBERS, 2, False),
    "4 bytes, multiples of 65536": (65536 * ODD_NUMBERS, 4, True),
    "4 bytes, multiples of 32768": (32768 * ODD_NUMBERS, 4, False),
    "2 bytes, 99.1% swapped": (_mix(256 * ODD_NUMBERS, 0.991), 2, True),
    "2 bytes, 98.9% swapped": (_mix(256 * ODD_NUMBERS, 0.989), 2, False),
    "4 bytes, 99.1% swapped": (_mix(65536 * ODD_NUMBERS, 0.991), 4, True),
    "4 bytes, 98.9% swapped": (_mix(65536 * ODD_NUMBERS, 0.989), 4, False),
    "swapped, the rest infinite": (_mix(65536 * ODD_NUMBERS, 0.5, np.inf), 4, True),
    "swapped, the rest NaN": (_mix(65536 * ODD_NUMBERS, 0.5, np.nan), 4, True),
    "19 swapped integers": (256 * ODD_NUMBERS[:19], 2, False),
    "20 swapped integers": (256 * ODD_NUMBERS[:20], 2, True),
    "integers just below where floats end up": (4.8e8 + SPREAD, 4, False),
    "integers at the low end of floats": (5.2e8 + SPREAD, 4, True),
    "integers at the high end of floats": (2.18e9 + SPREAD, 4, True),
    "integers just above where floats end up": (2.22e9 + SPREAD, 4, False),
    "99.1% where floats end up": (_mix(1e9 + SPREAD, 0.991), 4, True),
    "98.9% where floats end up": (_mix(1e9 + SPREAD, 0.989), 4, False),
    "99.1% tiny": (_mix(0.9e-25, 0.991), None, True),
    "98.9% tiny": (_mix(0.9e-25, 0.989), None, False),
    "all just not tiny": (_mix(1.1e-25, 1), None, False),
    "6% huge, 6% tiny": (_mix(1.1e25, 0.06, _mix(0.9e-25, 0.12)), None, True),
    "4% huge, 8% tiny": (_mix(1.1e25, 0.04, _mix(0.9e-25, 0.12)), None, False),
    "8% huge, 4% tiny": (_mix(1.1e25, 0.08, _mix(0.9e-25, 0.12)), None, False),
    "6% not quite huge, 6% tiny": (_mix(0.9e25, 0.06, _mix(0.9e-25, 0.12)), None, False),
    "6% infinite, 6% tiny": (_mix(np.inf, 0.06, _mix(0.9e-25, 0.12)), None, False),
}


@pytest.mark.parametrize("name", LIMITS)
def test_the_limits_of_what_is_flagged(name: str):
    values, size, flagged = LIMITS[name]
    assert values_look_misread(values.astype(np.float32), size) == flagged


def test_large_data_is_not_sampled_in_columns():
    width = 343  # a regular step of the same size would see the first column only
    big = np.zeros((width * 100, width), dtype=np.float32)
    big[:, 1:] = 1e-40
    assert values_look_misread(big)


def test_only_data_with_a_header_is_checked():
    odd = ArraySource({0: np.full((4, 3, 5), 1e-40, dtype=np.float32)})
    dataset = ProjDataset(odd)
    assert not dataset.looks_misread(Selection.initial(dataset.info))
    odd.info = dataclasses.replace(odd.info, header=HeaderReport())
    dataset = ProjDataset(odd)
    assert dataset.looks_misread(Selection.initial(dataset.info))
    good = small_demo()
    good.info = dataclasses.replace(good.info, header=HeaderReport())
    assert not ProjDataset(good).looks_misread(Selection.initial(good.info))
