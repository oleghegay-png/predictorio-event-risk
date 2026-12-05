# Coding-agent integration task

Work in the existing `predictorio-event-risk` repository on a new branch. This folder is a standalone starter package; integrate it carefully rather than replacing the repository wholesale.

## First inspect
1. Run `git status --short --branch` and list the repository files.
2. Check whether `src/`, `tests/`, `pyproject.toml`, `AGENTS.md` or similarly named files already exist.
3. Do not overwrite existing project files without showing the exact proposed merge.
4. Preserve the existing README and its Development Workflow section. Add a section or a separate `README_MVP.md` rather than replacing it.

## Integrate
- Add `src/predictorio/` package files.
- Add the four tests from this package without deleting existing tests.
- Add the example CSV schemas under `data/`.
- Merge dependencies and entry points from `pyproject.toml` into the existing project configuration if one exists.
- Merge the research invariants from `AGENTS.md` into any existing agent instructions.
- Add `PROJECT_SCOPE.md` and this integration note if useful.

## Verify
- Run the entire existing test suite plus the new tests.
- Run `python -m predictorio.demo` and confirm the output says synthetic fixture / not real market evidence.
- Run `python -m predictorio.cli --help`.
- Review the diff for accidental changes, secrets, credentials or synthetic data presented as real evidence.

## Do not
- Do not access the network or request API keys in this integration task.
- Do not add a sponsor integration, LLM orchestration, database or frontend yet.
- Do not turn the naive t-statistic into a significance verdict.
- Do not change the event-study windows or PIT rules without reporting the proposed change and its methodological reason.
- Do not commit or push. Show the diff and test results for human review first.
