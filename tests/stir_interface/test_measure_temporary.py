# SPDX-License-Identifier: Apache-2.0
"""TEMPORARY, removed before the pull request: times segment reads on GitHub's machines. Fails to show its output."""

import os
import subprocess
import sys

import pytest

pytest.importorskip("stir")

CODE = r"""
import os, subprocess, sys, tempfile, time, random, statistics
import numpy as np
import stir
f = os.path.join(tempfile.mkdtemp(), "a.hs")
sc = stir.Scanner.get_scanner_from_name("Siemens mMR")
info = stir.ProjDataInfo.construct_proj_data_info(sc, 1, 3, 252, 172, False)
p = stir.ProjDataInterfile(stir.ExamInfo(), info, f); p.fill(1.0); del p
p = stir.ProjData.read_from_file(f)
n = os.cpu_count(); res = []
for load in (0, 1, n, 2 * n):
    busy = [subprocess.Popen([sys.executable, "-c", "while 1: pass"]) for _ in range(load)]
    time.sleep(2 if load else 0); t0 = time.time(); out = []
    try:
        while time.time() - t0 < 2 and len(out) < 30:
            t = time.time(); p.get_segment_by_view(random.choice((0, 1, -1, 2, -2, 3, -3))); out.append(time.time() - t)
    finally:
        [b.kill() for b in busy]; [b.wait() for b in busy]
    res.append(f"load {load}: {statistics.median(out)*1e3:.0f}/{max(out)*1e3:.0f}ms")
print("RESULT cores", n, " | ".join(res))
"""


@pytest.mark.skipif("smalllong" in os.environ.get("STIR_TEST_PROJDATA", "smalllong"), reason="once, on a quiet machine")
def test_measure():
    lines = []
    for name, value in (("X", "1"), ("OMP_WAIT_POLICY", "PASSIVE"), ("GOMP_SPINCOUNT", "1000"), ("OMP_NUM_THREADS", "1")):
        env = {k: v for k, v in os.environ.items() if k not in ("OMP_NUM_THREADS", "GOMP_SPINCOUNT")} | {name: value}
        done = subprocess.run([sys.executable, "-c", CODE], env=env, capture_output=True, text=True, check=False)
        found = [line for line in done.stdout.splitlines() if line.startswith("RESULT")]
        lines.append(f"{sys.platform} {name}={value}: {found or done.stderr[-500:]}")
    pytest.fail("MEASURED\n" + "\n".join(lines))
