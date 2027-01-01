# SPDX-License-Identifier: Apache-2.0
"""The camera of the 3D scanner view: above all, that the picture is not mirrored."""

import numpy as np
import pytest

from pet_projection_data_visualization.viewmodel.camera import ALONG_AXIS, SIDE, Camera, facing_view


def test_seen_from_the_bed_the_axes_are_not_mirrored():
    x, y, z, o = ALONG_AXIS.project(np.array([[10, 0, 0], [0, 10, 0], [0, 0, 10], [0, 0, 0.0]]), 200, 200, 100)
    assert x[0] > o[0] and x[1] == pytest.approx(o[1])  # +x is to the right
    assert y[1] > o[1] and y[0] == pytest.approx(o[0])  # +y is down
    assert z[2] < o[2]  # +z is nearer


def test_the_default_camera_is_not_mirrored_either():
    # the sign of the triple product of the projected axes is the same from everywhere
    def handedness(camera):
        right, up = camera.screen_axes()
        return np.linalg.det(np.stack([right, up, camera.eye_direction()]))

    assert handedness(ALONG_AXIS) == pytest.approx(-1)
    for camera in (Camera(), SIDE, Camera(130, -40)):
        assert handedness(camera) == pytest.approx(-1)


@pytest.mark.parametrize("phi", np.radians([-4.1, 1.0, 45, 90, 135, 179]))
def test_facing_view_looks_along_the_lors(phi):
    along = np.array([-np.sin(phi), np.cos(phi), 0])
    assert abs(facing_view(phi).eye_direction() @ along) > 0.999


def test_limits():
    assert Camera().rotated(0, 500).elevation == 89 and Camera().rotated(0, -500).elevation == -89
    assert Camera().zoomed(100).zoom == 5 and Camera().zoomed(0.001).zoom == 0.5


def test_turning_right_round_comes_back():
    camera = Camera()
    for _ in range(72):
        camera = camera.rotated(5, 0)
    assert camera.azimuth == pytest.approx(Camera().azimuth)


@pytest.mark.parametrize("elevation", [-89, 0, 89])
def test_every_direction_projects_to_finite_points(elevation):
    points = np.array([[100, 0, 0], [0, -100, 0], [0, 0, 100], [0, 0, -100.0]])
    for azimuth in range(-180, 180, 30):
        for size in (1, 300):
            assert np.isfinite(Camera(azimuth, elevation, 5).project(points, size, size, 100)).all()


def test_a_sphere_of_the_extent_fits_the_shorter_side():
    directions = np.random.default_rng(0).normal(size=(2000, 3))
    sphere = 100 * directions / np.linalg.norm(directions, axis=1, keepdims=True)
    screen = Camera().project(sphere, 300, 200, 100)
    assert 0 <= screen[:, 1].min() < 5 and 195 < screen[:, 1].max() <= 200


def test_the_kept_directions_are_those_of_the_camera_and_cannot_be_changed():
    """The directions are worked out once per pair of angles and then shared (docs/UPDATE_SPEED.md)."""
    for azimuth, elevation in ((-52.0, 20.0), (0.0, 0.0), (135.0, -40.0), (-52.0, 20.0)):
        camera = Camera(azimuth, elevation)
        eye, (right, up) = camera.eye_direction(), camera.screen_axes()
        a, e = np.radians(azimuth), np.radians(elevation)
        assert eye == pytest.approx([np.sin(a) * np.cos(e), -np.sin(e), np.cos(a) * np.cos(e)])
        assert np.stack([eye, right, up]) @ np.stack([eye, right, up]).T == pytest.approx(np.eye(3), abs=1e-12)
        for kept in (eye, right, up):  # another camera with these angles gets the same arrays
            with pytest.raises(ValueError, match="read-only"):
                kept[0] = 9.0
    assert Camera(10.0, 5.0).eye_direction() != pytest.approx(Camera(11.0, 5.0).eye_direction())
    assert Camera(10.0, 5.0, zoom=2.0).eye_direction() is Camera(10.0, 5.0).eye_direction()
