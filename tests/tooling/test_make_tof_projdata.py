# SPDX-License-Identifier: Apache-2.0
"""scripts/make_tof_projdata.py against a fake ``stir`` module. The real run is in
tests/stir_interface/test_real_stir_integration.py, which needs STIR."""

import types

import numpy as np
import pytest

from helpers import load_script

mk = load_script("make_tof_projdata")


class FakeScanner:
    def __init__(self, name, tof_bins):
        self.name, self.tof_bins = name, tof_bins

    def get_max_num_timing_poss(self):
        return self.tof_bins

    def get_num_detectors_per_ring(self):
        return 576


class FakeSegment:
    def __init__(self, segment, tof):
        self.segment, self.tof, self.value = segment, tof, np.zeros(0, np.float32)

    def fill(self, value):
        self.value = np.fromiter(value, np.float32)


def make_fake_stir(scanners, version="6.5"):
    """``version`` decides which TOF mashing factors are refused, as in the real STIR of that version."""
    calls = {}

    class Scanner:
        @staticmethod
        def get_scanner_from_name(name):
            return scanners.get(name, FakeScanner("Unknown", 1))

    class ProjDataInfo:
        @staticmethod
        def construct_proj_data_info(scanner, span, max_delta, views, tang, arc, mash):
            calls["info"] = (scanner.name, span, max_delta, views, tang, arc, mash)
            n = scanner.tof_bins // mash
            if version == "6.5" and scanner.tof_bins % mash:
                raise RuntimeError(f"TOF mashing factor ({mash}) should divide {scanner.tof_bins}")
            if version == "6.4" and n % 2 == 0:
                raise RuntimeError("Number of TOF bins should be an odd number")
            return types.SimpleNamespace(
                max_delta=max_delta, tof=(-(n // 2), -(n // 2) + n - 1), views=views, tangential=tang
            )

    class ProjDataInMemory:
        def __init__(self, exam_info, info):
            self.info, self.segments = info, {}

        def get_min_segment_num(self):
            return -self.info.max_delta

        def get_max_segment_num(self):
            return self.info.max_delta

        def get_min_tof_pos_num(self):
            return self.info.tof[0]

        def get_max_tof_pos_num(self):
            return self.info.tof[1]

        def get_num_views(self):
            return self.info.views

        def get_num_tangential_poss(self):
            return self.info.tangential

        def get_num_axial_poss(self, segment):
            return 4 - abs(segment)

        def get_empty_segment_by_view(self, segment, make_odd, tof):
            return FakeSegment(segment, tof)

        def set_segment(self, seg):
            self.segments[(seg.segment, seg.tof)] = seg.value

        def write_to_file(self, path):
            calls["written"] = path

    class ImagingModality:
        PT = "PT"

        def __init__(self, kind):
            self.kind = kind

    stir = types.SimpleNamespace(
        Scanner=Scanner,
        ProjDataInfo=ProjDataInfo,
        ProjDataInMemory=ProjDataInMemory,
        ExamInfo=lambda *a: object(),
        ImagingModality=ImagingModality,
        SegmentIndices=lambda s, t: (s, t),
    )
    return stir, calls


def test_every_bin_of_the_file_has_its_own_number(tmp_path):
    stir, _ = make_fake_stir({"X": FakeScanner("X", 4)})
    pd = mk.make_tof_projdata(stir, str(tmp_path / "tof.hs"), ("X",), tof_bins=4, num_tangential=7)
    values = np.concatenate(list(pd.segments.values()))
    assert values.size == 4 * (3 + 4 + 3) * 36 * 7  # TOF bins, sinograms, views, tangential positions
    np.testing.assert_array_equal(np.sort(values), np.arange(1, values.size + 1))


def test_the_fill_values_count_along_tangential_then_axial_then_view(tmp_path):
    stir, _ = make_fake_stir({"X": FakeScanner("X", 4)})
    pd = mk.make_tof_projdata(stir, str(tmp_path / "tof.hs"), ("X",), tof_bins=4, num_tangential=7)
    values = mk.fill_values(pd, -1, -2)
    assert values.shape == (36, 3, 7)
    assert [values[0, 0, 0], values[0, 0, 1], values[0, 1, 0], values[1, 0, 0]] == [1, 2, 8, 22]


@pytest.mark.parametrize("version", ["6.4", "6.5"])
@pytest.mark.parametrize(
    ("max_bins", "wanted", "bins"),
    [
        (55, 1, 5),  # one bin would not be TOF
        (55, 2, 5),
        (55, 4, 5),
        (55, 5, 5),
        (55, 6, 5),
        (55, 8, 5),  # as near to 11: the smaller file
        (55, 9, 11),
        (55, 34, 55),
        (55, 99, 55),
        (13, 5, 13),  # a prime number of bins cannot be divided
        (264, 5, {"6.4": 3, "6.5": 4}),  # Vision 600
        (512, 5, {"6.4": 5, "6.5": 4}),  # UPENN_5rings: no odd divisor, so STIR 6.4 gets a factor that does not divide
    ],
)
def test_the_nearest_number_of_tof_bins_that_divides_is_used_if_stir_accepts_it(
    tmp_path, version, max_bins, wanted, bins
):
    stir, _ = make_fake_stir({"X": FakeScanner("X", max_bins)}, version)
    pd = mk.make_tof_projdata(stir, str(tmp_path / "tof.hs"), ("X",), tof_bins=wanted)
    expected = bins[version] if isinstance(bins, dict) else bins
    assert len({k for _, k in pd.segments}) == expected


def test_the_error_of_stir_is_raised_when_it_accepts_no_factor(tmp_path):
    stir, _ = make_fake_stir({"X": FakeScanner("X", 2)}, "6.4")
    with pytest.raises(RuntimeError, match="odd number"):
        mk.make_tof_projdata(stir, str(tmp_path / "tof.hs"), ("X",))


def test_first_tof_capable_scanner_is_used_and_unknown_names_are_skipped():
    stir, _ = make_fake_stir({"B": FakeScanner("B", 33), "C": FakeScanner("C", 55)})
    assert mk.find_tof_scanner(stir, ("A", "B", "C")).name == "B"
    with pytest.raises(RuntimeError, match=r"no.*TOF|TOF information"):
        mk.find_tof_scanner(stir, ("A", "D"))


def test_make_tof_projdata_fills_every_segment_and_tof_bin_and_writes(tmp_path):
    stir, calls = make_fake_stir({"Discovery 690": FakeScanner("Discovery 690", 55)})
    out = str(tmp_path / "tof.hs")
    pd = mk.make_tof_projdata(stir, out)
    assert calls["written"] == out
    assert calls["info"] == ("Discovery 690", 1, 1, 576 // 2 // 8, 101, False, 11)
    assert set(pd.segments) == {(s, k) for s in (-1, 0, 1) for k in range(-2, 3)}
    for (s, k), values in pd.segments.items():
        np.testing.assert_array_equal(values, mk.fill_values(pd, s, k).ravel())


def test_command_line_checks_its_arguments(tmp_path):
    with pytest.raises(SystemExit):
        mk.main([str(tmp_path / "tof.s")])  # must be the .hs header
    with pytest.raises(SystemExit):
        mk.main([str(tmp_path / "tof.hs"), "--tof-bins", "1"])


def test_command_line_runs_with_the_given_scanner(tmp_path, monkeypatch, capsys):
    stir, calls = make_fake_stir({"X": FakeScanner("X", 20)})
    monkeypatch.setattr(mk.importlib, "import_module", lambda name: stir)
    out = tmp_path / "sub" / "tof.hs"
    assert mk.main([str(out), "--scanner", "X", "--tof-bins", "4"]) == 0
    assert calls["written"] == str(out) and out.parent.is_dir()
    assert calls["info"][0] == "X" and calls["info"][-1] == 5
    assert "TOF bins -2..1" in capsys.readouterr().out
