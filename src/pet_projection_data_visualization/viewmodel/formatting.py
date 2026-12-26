# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""Pure functions turning model objects into the text the view shows."""

from __future__ import annotations

import math
import os
from pathlib import Path

from ..model import HeaderReport, ProjDataInfo, Selection, SliceImage, SliceMode, SliceStats, TofMode


def describe_dataset(info: ProjDataInfo) -> str:
    lines = [f"Source:      {info.name}"]
    lines += [f"{k}: {v}" for k, v in info.extra.items()]
    lines += [
        f"Segments:    {info.num_segments}  ({info.min_segment} .. {info.max_segment})",
        f"Views:       {info.num_views}  ({info.min_view} .. {info.max_view})",
        f"Tangential:  {info.num_tangential}  ({info.min_tangential} .. {info.max_tangential})",
        "Axial:       " + ", ".join(f"seg {s}: {info.num_axial(s)}" for s in info.segments),
        f"TOF bins:    {info.num_tof_bins}"
        + (f"  ({info.min_tof} .. {info.max_tof})" if info.is_tof else "  (non-TOF)"),
        f"Total bins:  {info.total_bins:,}  (~{info.total_bins * 4 / 1e6:.1f} MB as float32)",
    ]
    if size := describe_size_difference(info.header):
        lines.append(f"Data file:   {size}")
    return "\n".join(lines)


def describe_size_difference(header: HeaderReport | None) -> str:
    """How the data file's size differs from what the header says; empty when it does not."""
    if header is None or header.size_difference == 0:
        return ""
    if header.size_difference >= 1:
        return f"{1 + header.size_difference:.1f} times as long as the header says"
    percent = 100 * abs(header.size_difference)
    amount = f"{percent:.1f}%" if percent >= 0.1 else "less than 0.1%"
    return f"{amount} {'shorter' if header.size_difference < 0 else 'longer'} than the header says"


def describe_load_warning(header: HeaderReport | None, misread: bool) -> str:
    """What the user should know about how the data was read; empty when there is nothing."""
    parts: list[str] = []
    if header is not None and header.guesses:
        lines = ["The header does not say how the numbers are stored, so STIR guessed:"]
        for guess in header.guesses:
            why = f"'{guess.found}' is not recognised" if guess.found else "missing"
            lines.append(f"\N{BULLET} {guess.keyword}: {why}, read as {guess.assumed}")
        parts.append("\n".join(lines))
    if header is not None and header.too_long:
        parts.append(
            f"The data file is {describe_size_difference(header)}. The matrix sizes or the number of bytes "
            "per pixel may be wrong."
        )
    if misread:
        parts.append(
            "The values are far too large or too small for projection data. The number format or the byte "
            "order in the header is probably wrong."
        )
    if parts:
        parts.append("If the image looks wrong, correct the header and open the file again.")
    return "\n\n".join(parts)


_FORMAT_BY_SUFFIX = {".hs": "Interfile (read with STIR)", ".npy": "numpy .npy", ".npz": "numpy .npz"}


def describe_format(info: ProjDataInfo, path: str = "") -> str:
    """The data format: what the source says, else what the file name suggests, else what it is."""
    if info.extra.get("format"):
        return info.extra["format"]
    suffix = Path(path).suffix.lower()
    if suffix in _FORMAT_BY_SUFFIX:
        return _FORMAT_BY_SUFFIX[suffix]
    return f"{suffix[1:]} file" if suffix else ("file" if path else "in-memory data")


def data_summary(info: ProjDataInfo | None, path: str = "") -> str:
    """The Data rail button's hover peek: where the data comes from and its format."""
    if info is None:
        return "No data loaded"
    return f"{path or info.name}\nFormat: {describe_format(info, path)}"


def dataset_summary(info: ProjDataInfo) -> str:
    """The Data set rail button's hover peek: scanner, dimensions and whether it has TOF."""
    axial = sorted({info.num_axial(s) for s in info.segments})
    axial_text = str(axial[0]) if len(axial) == 1 else f"{axial[0]}-{axial[-1]}"
    tof = f"yes, {info.num_tof_bins} bins" if info.is_tof else "no"
    return "\n".join(
        [
            f"Scanner: {info.extra.get('scanner') or 'not recorded'}",
            (
                f"Segments {info.num_segments}, views {info.num_views}, axial {axial_text}, "
                f"tangential {info.num_tangential}"
            ),
            f"TOF: {tof}",
        ]
    )


def describe_slice(image: SliceImage, stats: SliceStats) -> str:
    rows, cols = image.shape
    return "\n".join(
        [
            f"Current slice  ({image.title})",
            f"shape:       {rows} x {cols}  ({image.row_axis} x {image.col_axis})",
            f"min / max:   {stats.minimum:.6g} / {stats.maximum:.6g}",
            f"mean / std:  {stats.mean:.6g} / {stats.std:.6g}",
            f"sum:         {stats.total:.6g}",
            f"non-zero:    {100 * stats.nonzero_fraction:.1f} %",
        ]
    )


def format_pixel(image: SliceImage, row: int, col: int, value: float) -> str:
    idx = image.indices_at(row, col)
    return f"{image.row_axis} {idx[image.row_axis]}, {image.col_axis} {idx[image.col_axis]}:  {value:.6g}"


def format_readout(
    info: ProjDataInfo, sel: Selection, image: SliceImage, row: int, col: int, value: float
) -> tuple[tuple[str, str], ...]:
    """(label, value) lines of the cursor readout: the bin under the cursor (segment, view, axial and
    tangential position, the TOF bin or reduction) and its value."""
    lor = {d: sel.get(d) for d in ("segment", "view", "axial", "tangential")}
    lor.update(image.indices_at(row, col))
    lines = [
        ("Segment", str(lor["segment"])),
        ("View", str(lor["view"])),
        ("Axial", str(lor["axial"])),
        ("Tangential", str(lor["tangential"])),
    ]
    if info.is_tof:
        lines.append(
            ("TOF bin", str(sel.tof))
            if sel.tof_mode is TofMode.BIN
            else ("TOF", f"{sel.tof_mode.name.capitalize()} of {info.num_tof_bins} bins")
        )
    lines.append(("Value", f"{value:.6g}"))
    return tuple(lines)


def format_profile_title(segment: int, view: int, axial: int, tangential: int, total: float) -> str:
    return f"segment {segment}, view {view}, axial {axial}, tangential {tangential}   (sum {total:.6g})"


def _short(value: float) -> str:
    return "n/a" if value != value else f"{value:.4g}"


def format_metrics(stats: SliceStats) -> tuple[tuple[str, str], ...]:
    """(label, value) pairs for the metric tiles under the image."""
    return (
        ("Min", _short(stats.minimum)),
        ("Max", _short(stats.maximum)),
        ("Mean", _short(stats.mean)),
        ("Std", _short(stats.std)),
        ("Sum", _short(stats.total)),
        ("Non-zero", f"{100 * stats.nonzero_fraction:.1f} %"),
    )


_MODE_CHIP = {SliceMode.SINOGRAM: "Sinogram", SliceMode.VIEWGRAM: "Viewgram", SliceMode.TANGENTIAL: "Tangential"}


LOG_CHIP = "log(1 + x)"  # shown with the log display: the colour bar and the levels are not counts then


def context_chips(info: ProjDataInfo, sel: Selection) -> tuple[str, ...]:
    """Short labels naming what is on screen: mode, segment, fixed position, TOF state."""
    chips = [
        _MODE_CHIP[sel.slice_mode],
        f"segment {sel.segment}",
        f"{sel.active_dimension} {sel.get(sel.active_dimension)}",
    ]
    if info.is_tof:
        chips.append(f"TOF bin {sel.tof}" if sel.tof_mode is TofMode.BIN else f"TOF {sel.tof_mode.name.lower()}")
    return tuple(chips)


def format_level_lock(lo: float, hi: float, log_display: bool = False) -> str:
    """Chip shown while the colour levels are locked, e.g. ``Levels locked 0 – 3.86``. A limit that is
    negligible next to the other (a float32 denormal above zero, say) is shown as 0."""
    span = max(abs(lo), abs(hi))
    lo, hi = (0.0 if abs(v) < 1e-6 * span else v for v in (lo, hi))
    return f"Levels locked {lo:.4g} – {hi:.4g}" + ("  (log)" if log_display else "")


def format_number(value: float) -> str:
    """Compact text for an editable number: 6 significant digits, scientific notation when needed."""
    return f"{float(value):.6g}"


def parse_number(text: str) -> float | None:
    """The finite float in ``text`` (``1e-8``, ``-3``, `` 2.5 ``), or None if it is not one."""
    try:
        value = float(text.strip().replace(",", "."))
    # guardlint: ignore[exceptions/no-silent-fallback] None says that it is not a number, and the caller handles that
    except (ValueError, AttributeError):
        return None
    return value if math.isfinite(value) else None


def clean_path(text: str) -> str:
    """Normalise a typed or pasted path: strip whitespace and one pair of surrounding quotes, expand ``~``."""
    text = (text or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    # not Path.expanduser(), which raises for an unknown user and also rewrites the rest of the path
    return os.path.expanduser(text) if text else ""  # noqa: PTH111 - see above
