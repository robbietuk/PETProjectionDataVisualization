# SPDX-License-Identifier: Apache-2.0
"""Scanner geometries for the tests of the 3D scanner view."""

import numpy as np

from pet_projection_data_visualization.model import ScannerGeometry


def geometry(
    detectors=64,
    rings=8,
    crystals=(4, 2),
    radius=100.0,
    spacing=5.0,
    tilt=0.0,
    views=32,
    segments=1,
    s=tuple(np.linspace(-60, 60, 13)),
    phi0=0.0,
    k=(40.0, 0.0, -40.0),
    min_view=0,
    min_axial=0,
    spread=None,
):
    """A cylindrical scanner with axial positions one ring apart, and 2 rings of tilt per segment.
    ``spread``: each segment merges ring differences up to this far from its own."""
    axial = {seg: rings - 2 * abs(seg) for seg in range(-segments, segments + 1)}
    return ScannerGeometry(
        radius=radius,
        ring_spacing=spacing,
        num_rings=rings,
        detectors_per_ring=detectors,
        tilt=tilt,
        crystals_per_block=crystals,
        min_view=min_view,
        phi=tuple(phi0 + np.pi * np.arange(views) / views),
        min_tangential=-(len(s) // 2),
        s=tuple(s),
        min_axial={seg: min_axial for seg in axial},
        m={seg: tuple((np.arange(n) - (n - 1) / 2) * spacing) for seg, n in axial.items()},
        h={seg: seg * spacing for seg in axial},
        min_tof=-1,
        k=k,
        ring_differences=None if spread is None else {seg: (2 * seg - spread, 2 * seg + spread) for seg in axial},
    )


def total_body(**changes):
    return geometry(
        **{
            **dict(
                detectors=592,
                rings=280,
                crystals=(8, 8),
                radius=389.0,
                spacing=3.9655,
                views=296,
                s=tuple(np.linspace(-300, 300, 151)),
            ),
            **changes,
        }
    )
