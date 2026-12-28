# Contributing

Issues and pull requests are welcome. For a new check or a new tool, open an issue first so we can agree on it before you write it.

## Set up

You need Python 3.10 or later, [uv](https://docs.astral.sh/uv/) and Foundry 1.10 or later.

```
git clone https://github.com/mariano-aguero/reentrix
cd reentrix
uv venv && uv pip install -e .
.venv/bin/reentrix setup
.venv/bin/python tests/test_reentrix.py
```

A test that needs a missing tool is skipped, so read the last line of the output. To run one group, pass its name: `tests/test_reentrix.py Vault`.

To try your copy as a plugin, start Claude Code with `claude --plugin-dir ./path/to/reentrix`.

## Where things are

| File | Holds |
|---|---|
| `cli.py` | commands, and the list of checks |
| `project.py` | the temporary copy, the build and the syntax tree |
| `hardhat.py` | what forge needs to compile a Hardhat project |
| `scanners.py` | checks that run another tool on the code |
| `quality.py` | checks that run or read the tests |
| `access.py` | who can change owners, roles and settings |
| `accounts.py` | who can change the record of another user |
| `verify.py` | proofs and fixes |
| `tools.py` | `doctor` and `setup` |

## Adding a check

1. Write a function that takes the project and a time limit and returns a `CheckRun`. Add it to `QUICK` or `DEEP` in `cli.py`, and its tool to `tools.py`.
2. Work on `project.copy(name)`, never on the user's folder.
3. A check that could not finish raises `CheckError`. It must never look like a check that found nothing.
4. Plant a bug in `tests/projects` or `examples/vault` that the check finds, next to correct code that it leaves alone.
5. Run it on a real public project and put the result in the PR. Many false alarms are a reason not to add it.

The package has no Python dependencies and should stay that way. Do not copy rules or code whose license is not compatible with MIT.

## Commits and PRs

Commit subjects follow [Conventional Commits](https://www.conventionalcommits.org): `type(scope): imperative summary`, lowercase, no period. One concern per PR. Add a line under `## Unreleased` in the CHANGELOG when users will notice the change. A PR needs CI in green and one approval.

## Releasing

Agents cache a plugin by its version, so users get a change only after the version goes up. Set the new one in `.claude-plugin/plugin.json`, `gemini-extension.json` and `pyproject.toml`, rename `## Unreleased` in the CHANGELOG, merge, tag the commit `v<version>` and publish a GitHub release with that section as notes. `release.yml` then uploads it to PyPI.
