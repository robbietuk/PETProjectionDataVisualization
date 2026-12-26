# SPDX-License-Identifier: Apache-2.0
"""``values_look_misread``: quiet on anything real, however noisy; True on values no real data has."""

import dataclasses

import numpy as np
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
