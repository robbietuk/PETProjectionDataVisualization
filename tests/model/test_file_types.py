# SPDX-License-Identifier: Apache-2.0
from pet_projection_data_visualization.model import ARRAY_FILE_TYPES, FILE_TYPES


def test_the_file_types_the_viewer_opens():
    assert [t.suffix for t in FILE_TYPES] == [".hs", ".npy", ".npz"]
    assert [t.suffix for t in ARRAY_FILE_TYPES] == [".npy", ".npz"]  # read without STIR
