# Changelog

Versions follow [Semantic Versioning](https://semver.org). Before 1.0, a minor bump can change behavior.

## 0.9.0

- `verify --skip-invariants` leaves out the project's invariants, which can be slow or fail at random. The result lists them in `not_run`.

## 0.8.0

- `verify` takes several tests, and one patch for all of them or one for each, with `-` for none. It compiles the project once, plus once for each patch. Before, almost every step of every bug compiled it again. With several tests it prints a list.
- The tests given to `verify` do not count as part of the suite, so a patch that also stops the test of another bug is no longer rejected for it.
- A test that is already in a subfolder of the test folder stays there, so its relative imports work.
- A patch that does not apply, does not compile or runs out of time is `not judged`, with exit code 2, and the other results are kept.
- `verify` stops at once when a path does not exist. `--fix` now goes after the tests.

## 0.7.0

- `fuzz` reports every broken invariant of a contract, not only the first one, with the calls that break it. It counts calls discarded by `vm.assume` as not tested, and lists how many calls to each function succeeded.
- A `setUp` that fails in `fuzz` is a `failing-test`, not a `broken-property`.

## 0.6.0

- New check, `accounts`: functions where anyone can change the record of another user. On 17 audits it had not seen it reported 2 known bugs, one of them missed by every other check. The [benchmark](benchmark/README.md#the-accounts-check) has the numbers and the noise.
- `access` accepts a call such as `roles.checkRole(ROLE, msg.sender)` as a check when the interface leaves out `view`, and follows `Base.f()` to that version of the function.

## 0.5.0

- `report.md` has one row per rule for findings below high severity. On 15 audits it went from 1,985 rows to 515. `report.json` still has one entry per finding.
- More names of the same problem are joined. `unchecked-return-value` is now `unused-return`, and `block-timestamp` is `timestamp`.
- Mocks inside the source folder are left out: folders with `mock` in their name and files that start with `Mock`.
- Benchmark of the scan and of the review skill on public audits, with the script and the results.

## 0.4.1

- Published on PyPI: `uv tool install reentrix`.

## 0.4.0

- Installs in Codex, GitHub Copilot CLI and Gemini CLI, and in Cursor, OpenCode and others through `npx skills`. The skill asks before installing the command where the agent does not provide it.

## 0.3.0

- Hardhat projects. forge compiles a temporary copy, and the checks that read the contracts run as usual. Checks that need tests in Solidity are shown as `skipped` when the project has none.
- Slither works on Foundry projects that change the `out` folder or also have a Hardhat config.
- Wake uses the compiler version and the optimizer settings of the project, and no longer compiles folders that are not contracts.

## 0.2.0

- `reentrix setup` lists the optional tools that are missing and installs them after asking.

## 0.1.0

- First version: scanners, access control, test quality, mutation, fuzzing, `verify` for proofs and fixes, and the review skill.
