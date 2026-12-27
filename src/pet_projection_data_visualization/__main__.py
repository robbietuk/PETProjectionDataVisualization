# SPDX-License-Identifier: Apache-2.0
import sys

from ._library_path import drop_current_folder

drop_current_folder()

from .cli import main  # noqa: E402 - only now does no import find a file in the current folder

sys.exit(main())
