# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly.
"""Keep a header from choosing which computers Windows connects to.

Windows connects to the server in a path such as ``\\\\server\\share\\scan.s`` as soon as a program looks at it. Only
the user decides which servers those are: by opening a file on one, or by giving one a drive letter.
"""

from __future__ import annotations

import os
import re

_UNC_DEVICE = re.compile(r"\\\\[?.]\\UNC\\", re.IGNORECASE)  # how Windows itself may write \\server\share


def _server(path: str) -> str | None:
    """The server in ``\\\\server\\share\\...``, or None if ``path`` is written in any other way."""
    found = re.match(r"\\\\([^\\]+)\\[^\\]", path.replace("/", "\\"))
    return None if found is None or found[1] in ("?", ".") else found[1].lower()


def is_on_other_computer(name: str, opened: str) -> bool:
    """Can ``name``, from the header ``opened``, lead Windows to a server that the user did not choose? True for every
    path that starts like one with a server (also one with a device, such as ``\\\\?\\C:\\``), except on the server
    that the header is on itself."""
    path = name.strip().replace("/", "\\")
    if not path.startswith(("\\\\", "\\??\\")):
        return False
    server = _server(path)
    if server is None or ".." in path.split("\\"):
        return True
    # ``realpath`` knows the server behind a drive letter
    places = (_UNC_DEVICE.sub(r"\\\\", place.replace("/", "\\")) for place in (opened, os.path.realpath(opened)))
    return server not in map(_server, places)
