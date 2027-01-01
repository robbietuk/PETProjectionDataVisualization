# SPDX-License-Identifier: Apache-2.0
"""system/app_icon.py and the icon files that packaging/ uses."""

import struct
from pathlib import Path

from helpers import load_script
from pet_projection_data_visualization.system.app_icon import APP_ID, icon_pictures

ICONS = Path(__file__).resolve().parents[2] / "packaging" / "icon"
PNG = b"\x89PNG\r\n\x1a\n"


def test_the_pictures_are_square_and_of_the_sizes_that_desktops_use():
    pictures = icon_pictures()
    assert all(data.startswith(PNG) for data in pictures)
    sizes = [struct.unpack(">II", data[16:24]) for data in pictures]
    assert sorted(sizes) == [(n, n) for n in (16, 24, 32, 48, 64, 128, 256)]


def test_the_menu_entry_on_linux_has_the_name_that_the_window_gives():
    assert load_script("make_installer", "packaging").APP_ID == APP_ID


def test_the_windows_icon_has_every_size():
    data = (ICONS / "app.ico").read_bytes()
    _, kind, count = struct.unpack("<HHH", data[:6])
    assert kind == 1
    entries = [struct.unpack("<BBBBHHII", data[6 + 16 * i : 22 + 16 * i]) for i in range(count)]
    assert [e[0] or 256 for e in entries] == [16, 20, 24, 32, 40, 48, 64, 128, 256]
    assert entries[-1][6] + entries[-1][7] == len(data)


def test_the_macos_icon_is_complete():
    data = (ICONS / "app.icns").read_bytes()
    assert data[:4] == b"icns" and struct.unpack(">I", data[4:8]) == (len(data),)
    at, kinds = 8, set()
    while at < len(data):
        kinds.add(data[at : at + 4])
        assert data[at + 8 : at + 16] == PNG
        at += struct.unpack(">I", data[at + 4 : at + 8])[0]
    assert at == len(data) and {b"ic07", b"ic08", b"ic13", b"ic14"} <= kinds
