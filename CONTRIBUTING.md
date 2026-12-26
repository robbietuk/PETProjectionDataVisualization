# Contributing

## Development setup

```sh
git clone git@github.com:robbietuk/PETProjectionDataVisualization.git
cd PETProjectionDataVisualization
python -m venv .venv && . .venv/bin/activate      # Python 3.11 or newer
pip install -e ".[test]"
pre-commit install                                  # optional: pip install pre-commit
QT_QPA_PLATFORM=offscreen pytest                    # the same command CI runs
```

The real-STIR tests run only where `import stir` works. Use a conda environment with conda-forge
`stir` and point the tests at a file with `STIR_TEST_PROJDATA=/path/to/file.hs`.

Once a week (and on demand) the `STIR master` workflow builds UCL/STIR `master` from source with the
Python bindings, cached with ccache, and runs the same tests against it. This catches STIR API
changes before they reach a conda-forge release. A failure comments on the one open issue labelled
`stir-master`, or opens that issue, and the next passing run closes it
(`scripts/ci_tracking_issue.sh`). The workflow is
[.github/workflows/stir-master.yml](.github/workflows/stir-master.yml); run it by hand from the Actions tab
(**STIR master** › **Run workflow**), optionally on another STIR branch, tag or commit.

### VS Code

`.vscode/launch.json` adds three configurations to the **Run and Debug** panel (Ctrl+Shift+D / Cmd+Shift+D).
Pick one from the drop-down and press F5:

- **Viewer: demo data** starts the viewer on the built-in synthetic data set (`--demo`, needs no STIR).
- **Viewer: pick a file** asks for a `.hs`, `.npy` or `.npz` file, then opens the viewer on it. Type the full
  path without quotes; `~` is not expanded. `.hs` files need STIR.
- **Pytest: current file** runs pytest on the test file open in the editor. Only this configuration sets
  `QT_QPA_PLATFORM=offscreen`; the viewer configurations open real windows.

VS Code recommends the extensions in `.vscode/extensions.json` (Python and Python Debugger) when you open the
folder. The configurations run the interpreter chosen with **Python: Select Interpreter**: pick the `.venv` from
the setup above, or a conda environment if you need STIR. The viewer must be installed in that environment. For
conda, run this once from the repository root:

```sh
conda env create -f environment.yml && conda activate stir-viewer
pip install -e .
```

Only these two files in `.vscode/` are tracked; others, such as `settings.json`, are git-ignored.

## Type checking

`src/`, `scripts/` and `packaging/` are type-checked with [Pyrefly](https://pyrefly.org) in strict mode, as a
pre-commit hook (so also in CI). The settings are in `pyproject.toml` under `[tool.pyrefly]`:

```sh
pre-commit run pyrefly-check --all-files            # the same check CI runs (pinned Pyrefly and dependencies)
pip install pyrefly==1.4.1 && pyrefly check         # or directly, against the active environment
```

The hook checks against numpy 2.4 (the newest numpy that installs on Python 3.11); a direct run uses the
numpy of the active environment, whose stubs can differ slightly. CI runs the hook.

What strict means here:

- Every function and method annotates all parameters and its return type; generic classes get their type
  arguments (`frozenset[str]`, `npt.NDArray[np.float32]`, `ChoiceOptions[SliceMode]`), and overriding methods
  carry `@override` (from `view/_compat.py`, since `typing.override` needs Python 3.12).
- No `Any`, written or inferred. The one exception is the `StirObject` alias in
  `stir_interface/swig_gateway.py`: the SWIG `stir` module has no type information, and that file converts
  everything it returns to plain Python and numpy types.
- pyqtgraph has no type information either. `typings/pyqtgraph/` holds stubs for the part of its API the
  view uses; extend them when the view starts using more of pyqtgraph.
- A suppression is narrow and says why: `# pyrefly: ignore[<error-kind>]  # <reason>`. Unused suppressions
  are errors.

The tests are not type-checked: they read optional view-model state and monkeypatch fakes on purpose,
which would need an `assert` or a suppression on most lines.

## Pull requests

All changes go to `main` through pull requests. Nothing is pushed to `main` directly.

1. Branch from `main`, named for the kind of change: `feature/...`, `fix/...`, `ci/...`, `docs/...`,
   `port/...`.
2. Add a line for every user-visible change under **Unreleased** in [CHANGELOG.md](CHANGELOG.md),
   under Added, Changed, Deprecated, Removed, Fixed or Security.
3. The pull request description says what changed and why, how it was tested, and anything that
   was not tested.
4. CI must be green: pre-commit, the tests on all three operating systems, real STIR, and the build.
   A pull request runs each Python version once, spread over the operating systems; `main` and releases run
   every combination. For all of them before merging (a Windows-only fix, say), run the workflow by hand on your
   branch: Actions › **tests** or **real STIR** › **Run workflow**. Changes under `src/` also build the desktop
   apps only after merging; run **app** by hand to try them first. A new push cancels the runs of the old commit.

## Agents

Claude agents triage issues, implement what the maintainer approves with `/approve`, review every pull
request and fix the findings. They never merge. How it works, the commands and the one-time setup are in
[docs/AGENT_WORKFLOW.md](docs/AGENT_WORKFLOW.md); the rules agents follow are in [CLAUDE.md](CLAUDE.md).

## Versioning

Versions are dates: `YEAR.MONTH.N`, where `N` counts the releases of that month from 0. The first release of
December 2026 is `2026.12.0`, the next one `2026.12.1`, and the first of January `2027.1.0` (no leading zero:
PyPI would drop it). The number says when a version came out, not whether it is compatible, so an incompatible
change to the command line, the Python API (`launch`, the sources) or the supported file layouts is marked
`**Breaking:**` in CHANGELOG.md.

The **git tag** (`v2026.12.0`) **is the only source of truth** for the version. No file in the repository holds
a version number: `pyproject.toml` declares `dynamic = ["version"]`, and hatch-vcs reads it from the latest tag
when the package is built or installed. `pet-projection-data-visualization --version` and
`pet_projection_data_visualization.__version__` report the same value. A build between tags gets a development
version such as `2026.12.1.dev5+g1a2b3c4`.

## Releasing

Releases are cut by [release.yml](.github/workflows/release.yml):

1. After every merge to `main` with entries under `## [Unreleased]`, it opens or updates one pull request,
   **Release YEAR.MONTH.N**, which moves those entries under the next version. Leave it open for as long as you like.
2. **Merge that pull request to release.** The workflow then tests the merged commit on every platform, builds the
   packages and the desktop apps, publishes to TestPyPI and then PyPI, and last creates the tag and a GitHub Release
   with the CHANGELOG section as its notes and the packages and apps attached.

Merges without Unreleased entries (docs, CI, tests) release nothing. The tag comes last, so a release that fails
leaves none: re-run the failed jobs of that run. If the fix needs a new commit, merge it and start the workflow by
hand on `main` (Actions › **release** › **Run workflow**).

For a pre-release, tag a commit on `main` by hand: `v2026.12.0rc1`, `b1` or `a1`, with no dash or dot before the
suffix (the same rule is in `pyproject.toml` and `scripts/release_notes.py`). It goes through the same steps, is
marked as a pre-release on PyPI and GitHub (pip installs it only with `--pre` or an explicit version), and takes its
notes from `## [2026.12.0rc1]` if present, otherwise from `## [Unreleased]`.

Set this up once before the first release:

- On test.pypi.org and on pypi.org, add a trusted publisher: owner `robbietuk`, repository
  `PETProjectionDataVisualization`, workflow `release.yml`, environments `testpypi` and `pypi`.
- In the repository settings, under Environments, create `testpypi` and `pypi`. Give `pypi` a required
  reviewer if a release should also wait for a click.
- In the repository settings, under Actions › General, turn on **Allow GitHub Actions to create and approve pull
  requests**.
