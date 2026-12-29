# SPDX-License-Identifier: Apache-2.0
"""The 3D scanner view as flat shapes: what is painted before what, and the pixels of the viewgram's plane."""

import numpy as np
import pytest

from fakes import small_demo
from helpers import need
from pet_projection_data_visualization.model import ProjDataset
from pet_projection_data_visualization.viewmodel import (
    ALONG_AXIS,
    SIDE,
    Camera,
    ImageType,
    ProjectionPaneViewModel,
    Role,
    facing_view,
)
from pet_projection_data_visualization.viewmodel.scanner_picture import (
    FAR_SIDE,
    MAX_REPEATED,
    SHADES,
    PanelSize,
    PanelTexture,
    ScannerPicture,
    colour_image,
    draw_axes,
    draw_scanner,
    panel_pixels,
    panel_texture,
)

GREY = np.repeat(np.arange(256, dtype=np.uint8)[:, None], 4, axis=1)


@pytest.fixture
def vm() -> ProjectionPaneViewModel:
    vm = ProjectionPaneViewModel()
    vm.show_dataset(ProjDataset(small_demo()))
    vm.hover_at(3, 2)
    return vm


def picture(vm: ProjectionPaneViewModel, camera: Camera) -> ScannerPicture:
    return draw_scanner(need(vm.scanner_boxes), vm.scanner_scene, camera, 300, 260)


@pytest.mark.parametrize("camera", [Camera(), ALONG_AXIS, SIDE, Camera(120, -50, 2)])
def test_every_box_is_in_one_wall(vm, camera):
    drawn = picture(vm, camera)
    assert len(drawn.far_wall) + len(drawn.near_wall) == len(need(vm.scanner_boxes))
    lit = sum(box.lit for box in drawn.far_wall + drawn.near_wall)
    assert lit == need(vm.scanner_scene).lit.sum() > 0
    assert all(0 <= box.shade <= SHADES for box in drawn.far_wall)


def test_from_inside_the_ends_planes_no_end_is_seen(vm):
    assert not picture(vm, SIDE).far_end and not picture(vm, SIDE).near_end
    assert picture(vm, ALONG_AXIS).far_end


def test_the_near_wall_is_nearer(vm):
    boxes = need(vm.scanner_boxes)
    camera = SIDE
    screen = camera.project(boxes.outer.mean(axis=1), 300, 260, boxes.extent)
    near = {tuple(np.round(np.mean(box.corners, axis=0))) for box in picture(vm, camera).near_wall}
    distance = [z for x, y, z in screen if tuple(np.round((x, y))) in near]
    assert distance and np.mean(distance) < screen[:, 2].mean()


def test_the_panel_covers_only_the_lines_behind_it(vm):
    vm.set_slice_mode(ImageType.VIEWGRAM)
    vm.hover_at(3, 2)
    panel = need(need(vm.scanner_scene).panel)
    front = facing_view(np.arctan2(-panel.normal[0], panel.normal[1]))
    back = Camera(front.azimuth + 180, -front.elevation)
    seen, turned = picture(vm, front), picture(vm, back)
    assert seen.panel is not None and seen.lines and seen.lines_in_front
    assert len(seen.lines) == len(turned.lines_in_front) and len(turned.lines) == len(seen.lines_in_front)
    assert {line.role for line in seen.marks} >= {Role.MARKER}
    assert not {line.role for line in seen.lines + seen.lines_in_front} & {Role.MARKER, Role.TOF}


def test_without_a_slice_only_the_scanner_is_drawn(vm):
    drawn = draw_scanner(need(vm.scanner_boxes), None, Camera(), 0, 0)  # a widget without a size is fine too
    assert drawn.far_wall and drawn.near_wall and not (drawn.fills or drawn.lines or drawn.marks or drawn.panel)
    assert not any(box.lit for box in drawn.far_wall + drawn.near_wall)


def test_colours_run_from_the_lower_to_the_upper_level():
    data = np.array([[np.nan, -1, 0, 5, 10, 99]], np.float32)
    assert colour_image(data, (0.0, 10.0), GREY)[0, :, 0].tolist() == [0, 0, 0, 128, 255, 255]


def test_a_colour_table_without_transparency_is_opaque():
    pixels = colour_image(np.array([[1, np.nan]], np.float32), (0.0, 1.0), GREY[::64, :3])
    assert pixels[0].tolist() == [[192, 192, 192, 255], [0, 0, 0, 0]]


def test_panel_pixels_need_the_image_of_the_same_slice(vm):
    vm.set_slice_mode(ImageType.VIEWGRAM)
    panel, data = need(need(vm.scanner_scene).panel), need(vm.scanner_image).data
    image = colour_image(data, need(vm.levels), GREY)
    pixels = need(panel_pixels(image, panel))
    assert pixels.shape == (len(panel.rows), len(panel.columns), 4)
    np.testing.assert_array_equal(pixels[-1, 0], image[panel.rows[-1], panel.columns[0]])
    assert panel_pixels(image[:-1], panel) is None and panel_pixels(image[:, :-1], panel) is None


def test_the_panels_size_is_measured_across_its_columns_and_rows(vm):
    vm.set_slice_mode(ImageType.VIEWGRAM)
    panel = need(need(vm.scanner_scene).panel)
    front = facing_view(np.arctan2(-panel.normal[0], panel.normal[1]))

    def edges(camera):
        a, b, _, d = need(picture(vm, camera).panel)
        return np.hypot(*np.subtract(b, a)), np.hypot(*np.subtract(d, a))

    size = need(picture(vm, front).panel_size)
    assert size.average == pytest.approx(edges(front)) and size.smallest == pytest.approx(edges(front))
    slanted = front.rotated(60, 30)
    size = need(picture(vm, slanted).panel_size)
    assert all(np.less(size.smallest, size.average)) and all(np.less(size.average, edges(slanted)))
    edge_on = need(picture(vm, ALONG_AXIS).panel_size)
    assert edge_on.average == pytest.approx((0, 0), abs=1e-6) == edge_on.smallest


def test_the_smallest_size_is_that_of_the_farthest_bins(vm):
    """Compared with how far apart two neighbouring lines at each side of the panel are drawn."""
    vm.set_slice_mode(ImageType.VIEWGRAM)
    boxes, scene = need(vm.scanner_boxes), need(vm.scanner_scene)
    a, b, c, d = need(scene.panel).corners
    camera = facing_view(np.arctan2(-need(scene.panel).normal[0], need(scene.panel).normal[1])).rotated(0, 50)

    def gap(part):  # between the lines at ``part`` and a little further, of 1 across all columns
        ends = [a + x * (b - a) for x in (part, part + 1e-4)] + [d + part * (c - d)]
        p, q, r = camera.project(np.array(ends), 300, 260, boxes.extent)[:, :2]
        (ux, uy), (vx, vy) = q - p, r - p
        return abs(ux * vy - uy * vx) / np.hypot(vx, vy) / 1e-4

    size = need(picture(vm, camera).panel_size)
    assert size.smallest[0] == pytest.approx(min(gap(0), gap(1 - 1e-4)), rel=1e-2)


def even(columns, rows):
    """The size of a panel that is seen face on: the same everywhere."""
    return PanelSize((columns, rows), (columns, rows))


def test_a_shrunk_panel_gets_no_more_pixels_than_the_screen_shows():
    for shown in np.linspace(1, 343, 50):
        texture = panel_texture(344, 100, even(shown, 100))
        assert texture.smooth and shown / 1.2 - 1 < texture.columns <= shown and texture.rows == 100
    assert panel_texture(344, 100, even(0, 0)) == PanelTexture(1, 1, smooth=True)  # edge on


def test_the_far_side_of_a_tilted_panel_counts():
    """Enlarged on average, but shrunk on the far side: painted with interpolation, or bins there are missing."""
    assert panel_texture(344, 100, PanelSize((350, 200), (300, 180))) == PanelTexture(344, 200, smooth=True)
    assert panel_texture(344, 100, PanelSize((400, 110), (380, 90))) == PanelTexture(344 * 2, 100, smooth=True)
    assert not panel_texture(344, 100, PanelSize((400, 120), (344, 100))).smooth
    assert panel_texture(344, 100, PanelSize((340, 100), (100, 100))).columns <= FAR_SIDE * 100


def test_a_screen_with_smaller_pixels_shows_more_of_them():
    assert panel_texture(344, 100, even(90, 40), 2) == panel_texture(344, 100, even(180, 80))
    assert not panel_texture(344, 100, even(172, 50), 2).smooth


def test_few_turns_need_another_texture():
    assert len({panel_texture(344, 100, even(shown, 150)).columns for shown in range(100, 200)}) <= 5


def test_an_enlarged_panel_keeps_its_pixels():
    assert panel_texture(344, 5, even(344, 90)) == PanelTexture(344, 5, smooth=False)
    # shrunk in one direction only: the bins are repeated in the other, so that they keep their edges there
    assert panel_texture(344, 5, even(200, 90)) == PanelTexture(181, 5 * 32, smooth=True)
    assert panel_texture(344, 5, even(200, 1e6)).rows <= MAX_REPEATED
    assert panel_texture(344, 3000, even(200, 1e6)).rows == 3000


def test_the_image_is_for_a_viewgram_while_the_view_is_shown(vm):
    assert vm.scanner_image is None  # a sinogram
    vm.set_slice_mode(ImageType.VIEWGRAM)
    assert vm.scanner_image is vm.image is not None
    vm.set_show_scanner_view(False)
    assert vm.scanner_image is None


@pytest.mark.parametrize("camera", [ALONG_AXIS, SIDE, Camera()])
def test_the_small_axes_follow_the_camera_and_have_their_letters_beyond_the_tips(camera):
    right, up = camera.screen_axes()
    axes = draw_axes(camera, (30.0, 200.0), 18)
    assert [axis.name for axis in axes] == ["x", "y", "z"]
    for i, axis in enumerate(axes):
        along = np.array([18 * right[i], -18 * up[i]])  # y goes down on the screen
        assert np.array(axis.tip) - (30.0, 200.0) == pytest.approx(along, abs=1e-9)
        letter = np.array(axis.letter) - (30.0, 200.0)
        length = np.hypot(*along)
        # 7 px beyond the tip, and at the origin itself for an axis that points at the eye
        assert np.hypot(*letter) == pytest.approx(length + min(length, 7.0), abs=1e-9)
