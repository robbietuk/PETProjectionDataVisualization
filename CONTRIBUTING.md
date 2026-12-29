# Contributing

## Development setup

```sh
git clone git@github.com:robbietuk/PETProjectionDataVisualization.git
cd PETProjectionDataVisualization
uv sync                                             # .venv with the viewer, the test tools and pre-commit
. .venv/bin/activate                                # Windows: .venv\Scripts\activate
pre-commit install                                  # runs the checks below on every git commit
QT_QPA_PLATFORM=offscreen pytest                    # the same tests CI runs
QT_QPA_PLATFORM=offscreen pytest -n auto --dist loadfile --max-worker-restart=0      # in parallel, as CI does
```

[uv](https://docs.astral.sh/uv/getting-started/installation/) 0.9.17 or newer installs the versions in `uv.lock`, the
same as the **tests** workflow, and downloads Python if there is none. An older uv warns `Failed to parse pyproject.toml`
and ignores the project's settings for uv: update it with `uv self update`, or the way you installed it.
`uv sync --python 3.11` tries another version. Without uv, use pip and Python 3.11 or newer; it takes the newest versions
instead. Do the same on macOS 13 or older, where the PySide6 in `uv.lock` does not install:

```sh
python -m venv .venv && . .venv/bin/activate
pip install -e ".[test]" pre-commit
```

To add or change a dependency, edit `pyproject.toml`, run `uv lock` and commit both files. CI fails if they don't match.

Pull requests and pushes to `main` test every supported Python once, on Linux or Windows, and run one Mac test, in
the **real STIR** workflow. Every Python on every system is tested before a release, and on demand with **Actions** ›
**tests** or **real STIR** › **Run workflow**. The **app** workflow builds the installers for a change under `src/` only
after it is merged.

When a check fails on `main`, its failed jobs run once more. If they fail again, an issue is opened and an agent
proposes a fix as a pull request ([docs/AGENT_WORKFLOW.md](docs/AGENT_WORKFLOW.md), "When a check fails on main").

The real-STIR tests run only where `import stir` works. STIR is not on PyPI, so uv can't install it: use a conda
environment with conda-forge `stir` and point the tests at a file with `STIR_TEST_PROJDATA=/path/to/file.hs`.

Once a week (and on demand) the `STIR master` workflow builds UCL/STIR `master` from source with the
Python bindings, cached with ccache, and runs the same tests against it. This catches STIR API
changes before they reach a conda-forge release. A failure comments on the one open issue labelled
`stir-master`, or opens that issue, and the next passing run closes it
(`scripts/ci_tracking_issue.sh`). The workflow is
[.github/workflows/stir-master.yml](.github/workflows/stir-master.yml); run it by hand from the Actions tab
(**STIR master** › **Run workflow**), optionally on another STIR branch, tag or commit.

### Test coverage

```sh
QT_QPA_PLATFORM=offscreen pytest --cov              # the lines and branches of the package that no test runs
QT_QPA_PLATFORM=offscreen pytest --cov --cov-report=html      # the same as pages: open htmlcov/index.html
```

One job of the **tests** workflow (Ubuntu, Python 3.13) measures the same. Its summary, on the page of the run, has
the table for the whole package and, on a pull request, the changed lines that no test runs. Those lines are also
marked in the **Files changed** tab. This only informs: low coverage does not fail the check. The real-STIR tests run
in another workflow and do not count here. The settings are in `pyproject.toml` under `[tool.coverage]`.

### VS Code

`.vscode/launch.json` adds three configurations to the **Run and Debug** panel (Ctrl+Shift+D / Cmd+Shift+D).
Pick one from the drop-down and press F5:

- **Viewer: demo data** starts the viewer on the built-in synthetic data set (`--demo`, needs no STIR).
- **Viewer: pick a file** asks for a `.hs`, `.npy` or `.npz` file, then opens the viewer on it. Type the full
  path; quotes around it and a `~` at its start are fine. `.hs` files need STIR.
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
and TOML, [Ruff](https://docs.astral.sh/ruff/) (lint and format), Pyrefly (types), [zizmor](https://docs.zizmor.sh)
(security of the workflows, settings in `.github/zizmor.yml`) and guardlint (this project's own rules). Pyrefly and guardlint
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
itself; on the command line, name the file:

```sh
git blame --ignore-revs-file .git-blame-ignore-revs <file>
```

### Updating the tools

Dependabot (`.github/dependabot.yml`) looks for new releases every week, and proposes one when it is a week old:

- one pull request for all the GitHub Actions
- one for each linting tool in `.pre-commit-config.yaml`: the `rev` of each hook repository, and the PySide6,
  Pillow and pytest that Pyrefly checks against

Each `rev` is the commit of a release, because a tag can be moved to other code, and the comment after it names the
version (`# frozen: v1.2.3`). Dependabot updates both. By hand, `pre-commit autoupdate --freeze --repo <url>` does the
same.

If an update brings new findings, fix them on its pull request. These stay by hand:

- the numpy that Pyrefly checks against, which stays at 2.4 while Python 3.11 is supported
- the minimum versions in `pyproject.toml`

The packages in `uv.lock` have their own weekly pull request, from
[uv-lock.yml](.github/workflows/uv-lock.yml): every package at its newest allowed release that is at least a week old,
tested with every Python on every system. Dependabot can't do this one: `uv.lock` holds two versions of numpy and
PySide6, an older one for Python 3.11, and Dependabot asks for one. `uv lock --upgrade` does the same by hand.

## Type checking

`src/`, `scripts/` and `packaging/` are type-checked with [Pyrefly](https://pyrefly.org) in strict mode, as a
pre-commit hook (so also in CI). The settings are in `pyproject.toml` under `[tool.pyrefly]`. A second hook checks
`tests/` with Pyrefly's default checks, set in `tests/pyrefly.toml`:

```sh
pre-commit run pyrefly-check --all-files            # both checks, as CI runs them (pinned Pyrefly and dependencies)
pre-commit run pyrefly-tests --all-files            # only the tests
pip install pyrefly==<version> && pyrefly check     # or directly, against the active environment
pyrefly check -c tests/pyrefly.toml
```

`<version>` is in the comment after the `rev` of the Pyrefly hook, in `.pre-commit-config.yaml`.

The hooks check against numpy 2.4 (the newest numpy that installs on Python 3.11); a direct run uses the
numpy of the active environment, whose stubs can differ slightly. CI runs the hooks.

What strict means here, for the package:

- Every function and method annotates all parameters and its return type; generic classes get their type
  arguments (`frozenset[str]`, `npt.NDArray[np.float32]`, `ChoiceOptions[ImageType]`), and overriding methods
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
own, which are in `lint/`: `rules.py`; `mvvm_rules.py` for the boundary between model, view model and view;
`viewmodel_rules.py`, which keeps objects and arrays of the model from the view; `view_rules.py`, which keeps picture files
and changes to the view model's objects out of the view; `view_data_rules.py`, which keeps calculations, decisions on
data and number formats out of it; and `colour_rules.py`, which finds colours outside `view/theme.py`. The settings are in `guardlint.toml`.

```sh
pre-commit run guardlint --all-files                # the check, and each rule on its own examples
pip install guardlint==<version>                    # for the commands below; the version after the hook's rev
guardlint exceptions                                # every exception with its reason
guardlint baseline                                  # take fixed findings out of the baseline
```

- Fix the cause of a finding. If the rule does not apply there, say why, at the end of the line or on the line above:
  `# guardlint: ignore[plugin/rule] <reason>`.
- `guardlint-baseline.json` records the findings from before guardlint was added. They do not fail the check until
  their code changes. Then fix them, or write an exception. Do not record new ones; only a new rule may add to it,
  with `guardlint baseline --allow-more <plugin/rule>`.
- `guardlint.toml` says which folder each MVVM rule is for. guardlint stops with an error if one of those folders is
  renamed, so update the settings with it. The rules read the names of the model and view-model members from the code.
  Run guardlint in the environment where the viewer is installed: without PySide6 and pyqtgraph it does not know what `self.vm` is.
- `_MAY_IMPORT` in `lint/mvvm_rules.py` lists the modules that the model, the view model and the view may import. A new
  folder in the package needs an entry in `ALLOWED_INTERNAL` in `tests/test_architecture.py`, and its rules in
  `guardlint.toml`.
- `no-data-maths-in-view` follows a view model's values through types, local variables and loops, not through an
  attribute of a widget or a call of another function. A calculation that it misses still belongs in the view model.
  It reports `<` and `>` between such a value and a number that is written in the view, or another such value. It leaves
  `==`, which also asks which row is chosen, and a comparison with something of a widget, which can be layout.
- `no-number-from-text-in-view` does not report a text that a function is given as a parameter, because that can be
  anything, such as the name of a colour. Both rules know by its declaration in `viewmodel/` that a member is a text.
- A rule that lists what is forbidden says nothing about what nobody thought of. List what is allowed where you can, and
  otherwise try many ways to write each violation, as `_WAYS_TO_HOLD` in `lint/view_rules.py` does, not only the reported one.
- `view-calls-commands` does not follow an array through an attribute of a widget or a call of another function, unless its
  type is known. So the arrays of what the view gets are read-only: `shown-arrays-are-read-only` asks for
  `make_read_only` (`viewmodel/read_only.py`) in each public dataclass that has one.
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

Claude agents triage issues, implement what the maintainer approves with `/approve`, review the
maintainer's pull requests and fix the findings. Only the maintainer starts one on other people's issues and pull
requests. They never merge. How it works, the commands and the one-time setup are in
[docs/AGENT_WORKFLOW.md](docs/AGENT_WORKFLOW.md); the rules agents follow are in [CLAUDE.md](CLAUDE.md).

## Versioning

Versions are dates: `YEAR.MONTH.N`, where `N` counts the releases of that month from 0. The first release of
December 2026 is `2026.12.0`, the next one `2026.12.1`, and the first of January `2027.1.0` (no leading zero:
Python packages drop it). The number says when a version came out, not whether it is compatible, so an incompatible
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
   **Release YEAR.MONTH.N**, which moves those entries under the next version and retakes the pictures in the README.
   The pictures that changed are shown in its description. Leave it open for as long as you like.
2. **Merge that pull request to release.** The workflow then tests the merged commit on every platform, builds the
   installers, installs and starts each one, and last creates the tag and a GitHub Release with the CHANGELOG section
   as its notes and these files attached: an installer each for Windows, macOS (Apple silicon and Intel) and Linux,
   and the wheel and source archive.

After the release, the README agent ([agent-readme.yml](.github/workflows/agent-readme.yml)) compares the README's text
with the app and, if something is out of date, opens a pull request with the corrections.

The pictures come from `python scripts/screenshots.py --readme` (needs `pip install -e ".[test]"`, and the Inter font to
look the same). To add one, add it to `README_PICTURES` there (or to `README_FILES`, if it is not a picture of the whole
window) and show it in the README; the tests check that both agree.

Merges without Unreleased entries (docs, CI, tests) release nothing. The tag comes last, so a release that fails
leaves none: re-run the failed jobs of that run. If the fix needs a new commit, merge it and start the workflow by
hand on `main` (Actions › **release** › **Run workflow**). That releases `main` as it is then: if other changes were
merged in the meantime, first move their entries from Unreleased to the version being released.

Something merged while a release still runs gets no release pull request at first, because the tag is missing, and its
run warns. Wait: the release run looks at `main` again when it is done. Do not start the workflow by hand before that: it
would release the same version a second time.

The section of a released version stays as it was at its tag. A pull request from before a release adds its line under
Unreleased, but when it is merged after the release, git puts that line under the released version without a conflict.
The tests then fail, on the pull request if they ran after the release and otherwise on `main`, and the release workflow
warns. On a pull request, first merge `main` into the branch. Then move the line to `## [Unreleased]`; it goes into the
next release. A pre-release with a section of its own keeps it too.

For a pre-release, the repository owner tags a commit on `main` by hand: `v2026.12.0rc1`, `b1` or `a1`, with no dash or dot before the
suffix (the same rule is in `pyproject.toml` and `scripts/release_notes.py`). It goes through the same steps, is
marked as a pre-release on GitHub, and takes its notes from `## [2026.12.0rc1]` if present, otherwise from `## [Unreleased]`.

Before the first release, once: in the repository settings, under Actions › General, turn on **Allow GitHub Actions to
create and approve pull requests**. The package is not published on PyPI.
