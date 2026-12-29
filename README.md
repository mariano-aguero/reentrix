<p align="center">
  <img src="https://raw.githubusercontent.com/mariano-aguero/reentrix/main/assets/banner.png" alt="reentrix: a snake that bites its own tail around a contract, next to a call that runs before the balance is set to zero">
</p>

# reentrix

[![CI](https://github.com/mariano-aguero/reentrix/actions/workflows/ci.yml/badge.svg)](https://github.com/mariano-aguero/reentrix/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/mariano-aguero/reentrix?color=22c55e)](https://github.com/mariano-aguero/reentrix/releases)
[![PyPI](https://img.shields.io/pypi/v/reentrix?color=22c55e)](https://pypi.org/project/reentrix/)
[![License: MIT](https://img.shields.io/badge/license-MIT-22c55e)](https://github.com/mariano-aguero/reentrix/blob/main/LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab?logo=python&logoColor=white)](https://github.com/mariano-aguero/reentrix/blob/main/pyproject.toml)
[![Solidity](https://img.shields.io/badge/Solidity-Foundry%20%7C%20Hardhat-363636?logo=solidity)](#hardhat-projects)
[![Agents](https://img.shields.io/badge/agents-Claude%20Code%20%7C%20Codex%20%7C%20Copilot%20%7C%20Gemini-7c3aed)](#install)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-2dd4bf)](https://github.com/mariano-aguero/reentrix/blob/main/CONTRIBUTING.md)

Security checks for Solidity projects built with Foundry or Hardhat. One command runs the scanners, checks who can call what, measures the test suite and joins the results per function.

```
reentrix scan path/to/project
reentrix verify path/to/project Exploit.t.sol --fix fix.patch
```

It is a first pass and a way to settle doubts. It does not replace an audit.

## Install

Needs Python 3.10 and [Foundry](https://getfoundry.sh) 1.10 or later.

### In a coding agent

Each of these adds the review skill. Then ask the agent for a security review of your project.

| Agent | Command |
|---|---|
| Claude Code | `/plugin install reentrix --marketplace mariano-aguero/reentrix` |
| Codex | `codex plugin marketplace add mariano-aguero/reentrix`<br>`codex plugin add reentrix@reentrix` |
| GitHub Copilot CLI | `copilot plugin marketplace add mariano-aguero/reentrix`<br>`copilot plugin install reentrix@reentrix` |
| Gemini CLI | `gemini extensions install https://github.com/mariano-aguero/reentrix` |
| Cursor, OpenCode and others | `npx skills add mariano-aguero/reentrix` |

In Claude Code the plugin also brings the `reentrix` command. In the others the skill asks you before installing it, or you can do it yourself as shown below.

### As a command

It needs no agent and uses no model:

```
uv tool install reentrix
```

### The other tools

Foundry is the only one that is required. The rest are optional, and `setup` installs the ones you are missing:

```
reentrix setup
```

It lists the exact commands and asks before running them. In a coding agent, the skill tells it to show you the same list and wait for your approval.

| Tools | Installed with |
|---|---|
| Slither, Wake, semgrep, zizmor | `uv`, at the versions this project is tested with |
| gitleaks, osv-scanner, medusa, z3 | `brew`, latest version |
| Necessist | `cargo`, only with `--all`: it compiles for a few minutes and needs Rust |

- Without `uv`, `brew` or `cargo`, `setup` lists what to install by hand. It never installs those three, or Foundry.
- `--yes` skips the question, for CI.
- `reentrix doctor` shows what is installed. A tool you leave out appears in the report as `missing`, never as zero findings.

### The semgrep rules

`setup` installs semgrep but not its rules. They come from [Decurity](https://github.com/Decurity/semgrep-smart-contracts) under CC BY-NC-SA 4.0, which **does not allow commercial use**. A paid audit is likely to count as commercial, so read the license first. If it fits your case:

```
reentrix rules
```

This downloads them at a fixed commit to `~/.cache/reentrix`. Without them, the `semgrep` check is shown as `missing` and everything else works the same.

## What it checks

| Check | Uses | Reports |
|---|---|---|
| `suite` | forge | failing tests |
| `lint` | forge lint | high, medium and low lints |
| `slither` | Slither | detectors above informational |
| `wake` | Wake | detectors above informational |
| `semgrep` | semgrep with [Decurity's rules](#the-semgrep-rules) | patterns taken from real DeFi exploits |
| `workflows` | zizmor | GitHub Actions that leak secrets or run untrusted input |
| `secrets` | gitleaks | keys and tokens in the working tree |
| `dependencies` | osv-scanner | known vulnerabilities in lockfiles outside `lib` and `node_modules` |
| `access` | own analysis | functions that change an owner, a role or a protected setting without checking the caller |
| `accounts` | own analysis | functions where anyone can change the record of another user |
| `smells` | own analysis | tests that assert nothing, compare a value with itself, accept any revert or mock the code under test |
| `coverage` | forge coverage | lines and branches reached, per function |
| `mutation` | forge test --mutate | edits to the code that no test notices |
| `fuzz` | forge | the project's invariants and fuzz tests, run for longer |
| `brutalize` | forge test --brutalize | code that breaks when memory is dirty |
| `symbolic` | forge test --symbolic, z3 | `check_` and `prove_` functions, for every input within the bounds |
| `medusa` | medusa | properties, when the project has a `medusa.json` |
| `necessist` | Necessist | lines of a test that can be removed without the test failing |
| `fork` | forge | tests that pass locally and fail on a live chain, with `--fork-url` |

`smells` and `mutation` matter most for generated test suites, which often reach every line and assert little.

## Hardhat projects

Install the dependencies of the project first, then scan it like any other. Foundry has to be installed, because reentrix compiles with `forge` in a temporary copy. Your project and its Hardhat config are not changed.

- Checks that read the contracts work: `slither`, `wake`, `semgrep`, `access`, `accounts`, `secrets`, `dependencies` and `workflows`. `lint` does too, from Solidity 0.8 on.
- `verify` works, with the proof written as a Solidity test.
- Checks that run or read the tests need tests in Solidity (`.t.sol`). Tests in JavaScript or TypeScript are not run, so those checks are shown as `skipped`.
- The Hardhat config is read as text and never run. reentrix takes the sources folder, the compiler version, the optimizer and `viaIR` from it. If yours computes them, add a `foundry.toml`, which is always used first.
- `dependencies` lists the vulnerable packages that contain Solidity, and only counts the rest.

## The report

`.reentrix/report.md` for people and `.reentrix/report.json` for scripts. Findings that several tools raise about one function are joined. In `report.md`, those below high severity share one row per rule. A table lists every function that can change state, with its caller check, tested lines, unnoticed changes and findings.

Options for `scan`:

- `--quick` leaves out mutation, fuzz, medusa and necessist.
- `--only CHECK ...` runs the named checks.
- `--files FILE ...` limits mutation to those files. Use it on a large project.
- `--budget SECONDS` limits each check. The default is 300.
- `--fork-url URL` and `--fork-block NUMBER` also run the tests on a live chain. The node sees the requests your tests make. The URL stays out of the report. `verify` takes both options too.
- `--fail-on SEVERITY` sets the exit code for CI.

Exit codes: 0 done, 1 finding at or above `--fail-on`, 2 could not run, 3 some check gave no full result.

## Settling a bug and its fix

Write a test that passes only while the bug exists, with imports as if it were in the test folder. `verify` runs it on a copy of the project. With `--fix` it applies the patch and requires three things: the attack stops working, the suite still passes, and no contract goes over the size limit.

Try it on the example, which has three planted bugs:

```
reentrix scan examples/vault
reentrix verify examples/vault examples/vault/poc/VaultPoC.t.sol --fix examples/vault/fix.patch
```

To settle several bugs, pass all their tests in one command: the project compiles once, plus once for each patch. Give one patch for all of them, or one for each in the same order, with `-` for a test that has no patch.

```
reentrix verify path/to/project A.t.sol B.t.sol --fix a.patch b.patch
```

The suite includes the project's invariants. They can be slow, and a random run can fail for a reason that has nothing to do with the patch. `--skip-invariants` leaves them out, and the result lists them in `not_run`: a fix that `holds` was not checked against those.

A fix that `holds` stopped that one test. It can still leave another way in.

## How much it finds

| | Known high severity bugs | Found |
|---|---|---|
| Scan alone, 15 public audits | 38 | **3** |
| Review skill, 3 small projects, two of them also in the row above | 6 | **6** |

Most of the bugs the scan missed were mistakes in the logic of each protocol, and scanners look for known patterns. Use it to clear those patterns and to choose where to read first, never as proof that a project is safe.

The review did better, but do not read it as 100%: the projects are few and small, the model recognised one of them, and a fourth review was stopped by the safety filter of the model. The rules, each bug, the limits and the script are in [benchmark](https://github.com/mariano-aguero/reentrix/blob/main/benchmark/README.md).

## Limits

- `access` reads Solidity, not intent. It treats any `caller()` in assembly as a check, and it misses an open write to roles kept in structs inside mappings, as in OpenZeppelin's AccessControl.
- `accounts` cannot tell a mistake from a function left open on purpose, such as claiming a reward for someone else. Most of its findings are of that kind, so they are rated medium and need reading.
- Nothing here finds economic attacks, price manipulation or wrong business rules by itself. Those need invariants written for the project, or a person.
- Mutation compiles and reruns the suite for each edit, with 64 runs per fuzz test and 16 per invariant. One file with 85 edits and a suite of 600 tests took 9 minutes on a 10-core laptop. A file that does not finish within `--budget` gives no result, and the report names it.
- Wake 5.0.0 compiles up to Solidity 0.8.38. On a newer version `wake` is shown as `failed`.
- Necessist needs a suite that passes, and a `Vm` interface that declares `envBytes`, which forge-std has. Version 4.1.0 asks for Rust 1.96; 3.3.1 builds with 1.92.
- Some unnoticed changes are harmless, such as `++i` turned into `i++`. Read them before writing a test.
- Overloads of one function are told apart by line, as in `transfer@42`.
- In a Hardhat project, the tests in JavaScript or TypeScript are not measured.

## Untrusted projects

Building and testing a project runs its code. Checks run on temporary copies, and a project with `ffi = true` is refused unless you pass `--allow-ffi`. Neither is a sandbox. Use a container for code you do not trust.

## The review skill

`skills/reentrix/SKILL.md` describes a review that starts from the report and only counts a bug when `verify` confirms it. The command line tool uses no model.

## Contributing

See [CONTRIBUTING.md](https://github.com/mariano-aguero/reentrix/blob/main/CONTRIBUTING.md). Report vulnerabilities as [SECURITY.md](https://github.com/mariano-aguero/reentrix/blob/main/SECURITY.md) says. Changes are listed in the [changelog](https://github.com/mariano-aguero/reentrix/blob/main/CHANGELOG.md).

## License

MIT. Slither, Wake, medusa and the other tools are separate programs with their own licenses.
