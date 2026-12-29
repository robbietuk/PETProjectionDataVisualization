# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""Synthetic TOF projection data for demos and tests."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import numpy.typing as npt

from ..model.geometry import ScannerGeometry
from ..model.info import DataFormat
from .array_source import ArraySource

# The demo's invented scanner, in mm: about the size of a clinical one.
RADIUS = 410.0
RING_SPACING = 6.5
BIN_SIZE = 8.0  # one tangential position
MAX_S = 300.0  # a demo too wide for the ring gets smaller bins, so that it reaches this far


def make_demo_source(
    num_segments: int = 5,
    num_views: int = 48,
    num_tangential: int = 61,
    axial_base: int = 24,
    tof_bins: int = 9,
    seed: int = 0,
) -> ArraySource:
    """Synthetic TOF data: a few hot spots seen as sinusoidal ridges.

    Each spot contributes, for a view angle theta, a ridge at tangential position
    ``s = x cos(theta) + y sin(theta)`` and sits along the LOR at
    ``u = -x sin(theta) + y cos(theta)``, which a Gaussian TOF kernel maps onto the TOF bins.
    Summing over TOF bins therefore gives the usual (non-TOF) sinogram.
    """
    if num_segments % 2 == 0:
        raise ValueError("num_segments must be odd (segments -k..k)")
    rng = np.random.default_rng(seed)
    half = num_segments // 2
    theta = np.pi * np.arange(num_views) / num_views  # (V,)
    tang = np.arange(num_tangential) - num_tangential // 2  # (T,)
    tof_centres = (np.arange(tof_bins) - (tof_bins - 1) / 2) * 5.0  # in tangential-pixel units
    # (x, y, z_fraction, amplitude). The information panel describes this phantom, see viewmodel/formatting.py
    spots = [(-12.0, 4.0, 0.35, 100.0), (8.0, -10.0, 0.60, 70.0), (14.0, 12.0, 0.45, 40.0)]
    sigma_tang, sigma_tof, sigma_z = 1.6, 3.5, 3.0

    segments: dict[int, npt.NDArray[np.float32]] = {}
    axial_counts: dict[int, int] = {}
    for seg in range(-half, half + 1):
        n_ax = max(axial_base - 4 * abs(seg), 4)
        z = np.arange(n_ax)
        arr = np.zeros((tof_bins, num_views, n_ax, num_tangential), dtype=np.float32)
        for x, y, zf, amp in spots:
            s = x * np.cos(theta) + y * np.sin(theta)  # (V,)
            u = -x * np.sin(theta) + y * np.cos(theta)  # (V,)
            ridge = np.exp(-0.5 * ((tang[None, :] - s[:, None]) / sigma_tang) ** 2)  # (V,T)
            tofw = np.exp(-0.5 * ((tof_centres[:, None] - u[None, :]) / sigma_tof) ** 2)  # (K,V)
            axw = np.exp(-0.5 * ((z - zf * (n_ax - 1)) / sigma_z) ** 2)  # (A,)
            arr += (amp * tofw[:, :, None, None] * axw[None, None, :, None] * ridge[None, :, None, :]).astype(
                np.float32
            )
        arr += rng.poisson(0.05, size=arr.shape).astype(np.float32)  # background counts
        segments[seg] = arr
        axial_counts[seg] = n_ax
    source = ArraySource(
        segments,
        name="demo phantom (synthetic)",
        geometry=_invented_geometry(axial_base, axial_counts, theta, tang, [float(c) for c in tof_centres]),
        copy=False,  # made here, so nothing else can change them
    )
    source.info = replace(source.info, data_format=DataFormat.DEMO)
    return source


def _invented_geometry(
    num_rings: int,
    axial_counts: dict[int, int],
    theta: npt.NDArray[np.float64],
    tang: npt.NDArray[np.int_],
    tof_centres: list[float],
) -> ScannerGeometry:
    """A scanner that fits the demo's bins: made up, but consistent with the phantom."""
    widest = int(np.abs(tang).max())
    size = BIN_SIZE if BIN_SIZE * widest < RADIUS else MAX_S / widest
    # at least enough rings for the first and last LOR of the most oblique segment
    num_rings = max(num_rings, *(n + 4 * abs(seg) for seg, n in axial_counts.items()))
    return ScannerGeometry(
        radius=RADIUS,
        ring_spacing=RING_SPACING,
        num_rings=num_rings,
        detectors_per_ring=576,
        tilt=0.0,
        crystals_per_block=(18, 6),
        min_view=0,
        phi=tuple(float(angle) for angle in theta),
        min_tangential=int(tang[0]),
        s=tuple(size * float(t) for t in tang),
        min_axial=dict.fromkeys(axial_counts, 0),
        m={seg: tuple((a - (n - 1) / 2) * RING_SPACING for a in range(n)) for seg, n in axial_counts.items()},
        # each segment has 4 rings more between its detectors than the last (it is 4 axial positions shorter)
        h={seg: 2 * RING_SPACING * seg for seg in axial_counts},
        # the phantom's TOF bins run along +u, STIR's along -u (see ScannerGeometry)
        k=tuple(-size * c for c in tof_centres) if len(tof_centres) > 1 else None,
        invented=True,
    )
