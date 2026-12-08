# Repository Guidelines

## Project Structure & Module Organization

`grader/` contains the Python 3.11+ CLI and grading pipeline. `tests/` holds pytest coverage; `fixtures/synthetic/` provides a C program for test variants. `configs/course/` contains the draft assignment, rubric, policies, test cases, and synthetic teacher assets. `scripts/` has regression and validation tools. The two `学生*/` directories are original student submissions used as compatibility samples; keep them unchanged. Runtime state belongs in ignored `workspace/`.

## Build, Test, and Development Commands

- `uv sync` installs the locked application and development dependencies.
- `uv run grader --help` lists CLI operations; `uv run grader doctor` checks local prerequisites. Add `--llm` to check the configured provider.
- `uv run pytest -q` runs the test suite. Sandbox tests skip when bubblewrap namespaces are unavailable.
- `uv run ruff check grader tests scripts` checks lint rules; `uv run ruff format --check grader tests scripts` checks formatting.
- `uv run python scripts/check_samples.py` reruns both original student samples in an isolated regression workspace.

Run `uv run grader assignment validate configs/course` after editing course configuration. GCC, bubblewrap, and libseccomp are required for sandbox execution.

## Coding Style & Naming Conventions

Use 4 spaces for Python indentation, snake_case for modules/functions, and `PascalCase` for classes. Follow existing type annotations and Ruff's 100-character line setting. Ruff enforces `E`, `F`, `I`, `B`, and `UP` rules. Keep policy checks and scoring deterministic; do not encode a student's filenames, CLI flags, menu choices, or source layout as universal requirements.

## Testing Guidelines

Name tests `tests/test_*.py` and functions `test_*`. Add focused regression cases for changed behavior, especially failure attribution, evidence, and security boundaries. Mark tests that require a working bubblewrap namespace with `@pytest.mark.sandbox`; reserve `live` for opt-in provider calls. There is no configured coverage threshold. Use synthetic fixtures or temporary directories instead of editing student samples.

## Commit & Pull Request Guidelines

Recent commits use short, descriptive Chinese subjects without a required prefix. Keep each commit focused. In pull requests, describe behavior and configuration changes, list commands run and any skipped sandbox tests, and link a relevant issue when one exists. Include representative CLI output for user-visible changes.

## Security & Configuration

Keep `.env` secrets out of commits, logs, LLM payloads, and sandbox mounts. Treat submissions as untrusted: never execute their scripts, Makefiles, or prebuilt binaries. Preserve anonymization and require teacher approval before formal grade export.
