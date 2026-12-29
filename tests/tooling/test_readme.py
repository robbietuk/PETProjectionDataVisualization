# SPDX-License-Identifier: Apache-2.0
"""README.md against the app: its pictures, its links and the command line it describes."""

import re

import pytest

from helpers import ROOT, load_script
from pet_projection_data_visualization.cli import build_parser

README = (ROOT / "README.md").read_text(encoding="utf-8")
SCREENSHOTS = ROOT / "docs" / "screenshots"

needs_docs = pytest.mark.skipif(not SCREENSHOTS.is_dir(), reason="the sdist does not ship docs/screenshots/")


def _heading_anchors() -> set[str]:
    """The anchors GitHub gives the headings: lower case, no punctuation, spaces as hyphens."""
    headings = re.findall(
        r"^#+ (.+)$", re.sub(r"^ *```.*?^ *```", "", README, flags=re.DOTALL | re.MULTILINE), re.MULTILINE
    )
    return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in headings}


def test_every_picture_in_the_readme_is_retaken_for_a_release():
    script = load_script("screenshots")
    shown = set(re.findall(r"docs/screenshots/([\w.-]+)", README))
    assert shown == script.README_FILES


@needs_docs
def test_the_stored_pictures_are_the_ones_the_script_takes():
    script = load_script("screenshots")
    assert {p.name for p in SCREENSHOTS.iterdir()} == script.README_FILES


def test_every_picture_has_an_alternative_text():
    assert "![](" not in README
    assert all(re.search(r'\balt="[^"]+"', tag) for tag in re.findall(r"<img [^>]*>", README))


@needs_docs
def test_links_inside_the_repository_lead_somewhere():
    blob = "https://github.com/robbietuk/PETProjectionDataVisualization/blob/main/"
    targets = [t.removeprefix(blob) for t in re.findall(r"\]\(([^)\s]+)\)", README)]
    for target in targets:
        if target.startswith("#"):
            assert target[1:] in _heading_anchors(), target
        elif not target.startswith("https://"):
            assert (ROOT / target.split("#")[0]).exists(), target


def test_the_readme_describes_the_options_the_command_line_has():
    options = {o for action in build_parser()._actions for o in action.option_strings} - {"-h", "--help"}
    assert {o for o in options if not re.search(rf"(?<![\w-]){o}(?![\w-])", README)} == set(), "not in the README"
    commands = re.findall(r"^pet-projection-data-visualization\b[^#\n]*", README, re.MULTILINE)
    used = {o for command in commands for o in re.findall(r"(?<=\s)--?[a-z][\w-]*", command)}
    assert commands and used <= options


def test_the_script_takes_every_picture(tmp_path, capsys):
    pytest.importorskip("PySide6")
    pytest.importorskip("pyqtgraph")
    image = pytest.importorskip("PIL.Image")
    script = load_script("screenshots")
    assert script.main(["--readme", "--out-dir", str(tmp_path)]) == 0, capsys.readouterr().err
    assert {p.name for p in tmp_path.iterdir()} == script.README_FILES
    for name, (_, width, _) in script.README_PICTURES.items():
        with image.open(tmp_path / name) as picture:
            assert picture.width == width, name
            assert picture.height >= script.README_HEIGHT, name
    with image.open(tmp_path / script.README_ANIMATION) as animation:
        assert animation.n_frames == 9  # the TOF bins of the demo data
    assert (tmp_path / script.README_ANIMATION).stat().st_size < 1_000_000  # it is downloaded with the README


def test_no_plot_is_cut_off_in_a_picture(monkeypatch, tmp_path, capsys):
    pytest.importorskip("PySide6")
    pytest.importorskip("pyqtgraph")
    script = load_script("screenshots")
    hidden = []
    take = script.grab_with_plots

    def take_and_measure(app, window, width):
        picture = take(app, window, width)
        hidden.append(script.hidden_plot_height(window))
        return picture

    monkeypatch.setattr(script, "grab_with_plots", take_and_measure)
    monkeypatch.setattr(script, "save_animation", lambda app, path: None)  # its frames have the size of the first
    assert script.main(["--readme", "--out-dir", str(tmp_path)]) == 0, capsys.readouterr().err
    assert len(hidden) >= len(script.README_PICTURES)
    assert max(hidden) <= 0
