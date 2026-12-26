# Contributing

## Development setup

```sh
git clone git@github.com:robbietuk/PETProjectionDataVisualization.git
cd PETProjectionDataVisualization
python -m venv .venv && . .venv/bin/activate      # Python 3.11 or newer
pip install -e ".[test]" pre-commit
pre-commit install                                  # runs the checks below on every git commit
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

## Linting

[pre-commit](https://pre-commit.com) runs every check on the code, on `git commit` and in CI: whitespace, YAML
and TOML, [Ruff](https://docs.astral.sh/ruff/) (lint and format), Pyrefly (types) and guardlint (this project's own rules). The last two
have their own sections below.

```sh
pre-commit run --all-files                          # everything CI's pre-commit job runs
pre-commit run ruff-check --all-files               # only Ruff's rules
pre-commit run ruff-format --all-files              # only the formatter
```

Ruff's rule groups are named in `pyproject.toml` under `[tool.ruff.lint]`, so a change in Ruff's defaults does
not affect them; an update can still add or drop rules inside a group. The hook runs with `--fix`: when it can
fix a finding it edits the file and the commit stops, so look at the change, `git add` it and commit again.
Say why after a `# noqa: RULE` unless the rule makes it obvious; the hook deletes the ones that are no longer
needed, with their reasons.

Ruff also formats the Python code, with its default style and the line length in `pyproject.toml`, and stops the
commit in the same way when it changes a file. A comma after the last item keeps a list or call on several lines.
The commits that only reformatted the code are in `.git-blame-ignore-revs`. GitHub's blame view skips them by
itself; for `git blame`, run this once in your clone:

```sh
git config blame.ignoreRevsFile .git-blame-ignore-revs
```

## Type checking

`src/`, `scripts/` and `packaging/` are type-checked with [Pyrefly](https://pyrefly.org) in strict mode, as a
pre-commit hook (so also in CI). The settings are in `pyproject.toml` under `[tool.pyrefly]`. A second hook checks
`tests/` with Pyrefly's default checks, set in `tests/pyrefly.toml`:

```sh
pre-commit run pyrefly-check --all-files            # both checks, as CI runs them (pinned Pyrefly and dependencies)
pre-commit run pyrefly-tests --all-files            # only the tests
pip install pyrefly==1.5.3 && pyrefly check         # or directly, against the active environment
pyrefly check -c tests/pyrefly.toml
```

The hooks check against numpy 2.4 (the newest numpy that installs on Python 3.11); a direct run uses the
numpy of the active environment, whose stubs can differ slightly. CI runs the hooks.

What strict means here, for the package:

- Every function and method annotates all parameters and its return type; generic classes get their type
  arguments (`frozenset[str]`, `npt.NDArray[np.float32]`, `ChoiceOptions[SliceMode]`), and overriding methods
  carry `@override` (from `view/_compat.py`, since `typing.override` needs Python 3.12).
- No `Any`, written or inferred. The one exception is the `StirObject` alias in
  `stir_interface/swig_gateway.py`: the SWIG `stir` module has no type information, and that file converts
  everything it returns to plain Python and numpy types.
- pyqtgraph has no type information either. `typings/pyqtgraph/` holds stubs for the part of its API the
  view and its tests use; extend them when more of pyqtgraph is used.
- A suppression is narrow and says why: `# pyrefly: ignore[<error-kind>]  # <reason>`. Unused suppressions
  are errors.

In the tests, annotations are optional, with one exception: **annotate a parameter that receives an object from this
project**, whether from a fixture, `parametrize` or a helper (`win: ViewerWindow`). Pyrefly does not look up what a
fixture returns, so it checks nothing that is done with a parameter that has no type. Also:

- `need(vm.image).data` (from `tests/helpers.py`) is for view-model state that is `None` until data is loaded: it
  returns the value, or fails the test if it is `None`.
- Replace a method with `monkeypatch.setattr(obj, "name", fake)` rather than by assigning to it.
- Suppressions follow the same rule as in the package. A test that passes a wrong value on purpose needs one.

## guardlint

[guardlint](https://github.com/robbietuk/guardlint) checks what Ruff and Pyrefly can't, such as an `except` that
hides an error, or a suppression with no reason. It runs as a pre-commit hook with its default rules and this project's
own, which are in `lint/rules.py`. The settings are in `guardlint.toml`.

```sh
pre-commit run guardlint --all-files                # the check, and each rule on its own examples
pip install guardlint==0.3.0                        # for the commands below; the version pre-commit uses
guardlint exceptions                                # every exception with its reason
guardlint baseline                                  # take fixed findings out of the baseline
```

- Fix the cause of a finding. If the rule does not apply there, say why, at the end of the line or on the line above:
  `# guardlint: ignore[plugin/rule] <reason>`.
- `guardlint-baseline.json` records the findings from before guardlint was added. They do not fail the check until
  their code changes. Then fix them, or write an exception. Do not record new ones; only a new rule may add to it,
  with `guardlint baseline --allow-more <plugin/rule>`.
- A review comment that keeps coming back can become a rule in `lint/rules.py`, with a bad and a good example.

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

The project follows [Semantic Versioning](https://semver.org/). The **git tag is the only source of
truth** for the version. No file in the repository holds a version number: `pyproject.toml` declares
`dynamic = ["version"]`, and hatch-vcs reads it from the latest `vMAJOR.MINOR.PATCH` tag when the
package is built or installed. `pet-projection-data-visualization --version` and
`pet_projection_data_visualization.__version__` report the same value.

| Change | Bump | Example |
| --- | --- | --- |
| Incompatible change to the command line, the Python API (`launch`, the sources), or supported file layouts | MAJOR | 1.4.2 -> 2.0.0 |
| New feature, backwards compatible | MINOR | 1.4.2 -> 1.5.0 |
| Bug fix only | PATCH | 1.4.2 -> 1.4.3 |

A build between tags gets a development version such as `1.4.3.dev5+g1a2b3c4`. Pre-releases use tags
like `v2.0.0rc1`, `v2.0.0b1` or `v2.0.0a1` (no dash or dot before the suffix; the same rule is in
`pyproject.toml` and `scripts/release_notes.py`). A pre-release is published to PyPI as a pre-release
(pip installs it only with `--pre` or an explicit version), and its GitHub Release is marked as a
pre-release; its notes come from `## [X.Y.ZrcN]` if present, otherwise from `## [Unreleased]`.
The first release is `v1.0.0`.

## Releasing

1. Open a pull request that renames `## [Unreleased]` in CHANGELOG.md to `## [X.Y.Z] - YYYY-MM-DD`,
   adds a new empty `## [Unreleased]` above it, and updates the compare links at the bottom. Merge it.
2. Tag the merge commit on `main` and push the tag:

   ```sh
   git switch main && git pull
   git tag -a vX.Y.Z -m "vX.Y.Z"
   git push origin vX.Y.Z
   ```

3. `build.yml` checks that the tag is a valid semantic version, that the built packages report the same
   version, and that CHANGELOG.md has a `## [X.Y.Z]` section. It then publishes to TestPyPI, then PyPI,
   and creates a GitHub Release with that changelog section as its notes.

Before the first release, set up the publishing side once:

- Add a trusted publisher on test.pypi.org and on pypi.org: owner `robbietuk`, repository
  `PETProjectionDataVisualization`, workflow `build.yml`, environments `testpypi` and `pypi`.
- In the repository settings, under Environments, create `testpypi` and `pypi`. Give `pypi` a required
  reviewer, so a release waits for a click.
