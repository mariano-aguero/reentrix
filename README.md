# solprobe

Security checks for Foundry projects. One command runs the scanners, checks who can call what, measures the test suite and joins the results per function.

```
solprobe scan path/to/project
solprobe verify path/to/project Exploit.t.sol --fix fix.patch
```

It is a first pass and a way to settle doubts. It does not replace an audit.

## Install

Needs Python 3.10 and [Foundry](https://getfoundry.sh) 1.10 or later. Not on PyPI yet:

```
git clone https://github.com/mariano-aguero/solprobe
uv tool install ./solprobe
solprobe doctor
```

`doctor` lists the optional tools that are missing and how to install them. A missing tool is shown in the report as `missing`, never as zero findings.

## What it checks

| Check | Uses | Reports |
|---|---|---|
| `suite` | forge | failing tests |
| `lint` | forge lint | high, medium and low lints |
| `slither` | Slither | detectors above informational |
| `secrets` | gitleaks | keys and tokens in the working tree |
| `dependencies` | osv-scanner | known vulnerabilities in lockfiles outside `lib` and `node_modules` |
| `access` | own analysis | functions that change an owner, a role or a protected setting without checking the caller |
| `smells` | own analysis | tests that assert nothing, compare a value with itself, accept any revert or mock the code under test |
| `coverage` | forge coverage | lines and branches reached, per function |
| `mutation` | forge test --mutate | edits to the code that no test notices |
| `fuzz` | forge | the project's invariants and fuzz tests, run for longer |
| `brutalize` | forge test --brutalize | code that breaks when memory is dirty |
| `symbolic` | forge test --symbolic, z3 | `check_` and `prove_` functions, for every input within the bounds |
| `medusa` | medusa | properties, when the project has a `medusa.json` |

`smells` and `mutation` matter most for generated test suites, which often reach every line and assert little.

## The report

`.solprobe/report.md` for people and `.solprobe/report.json` for scripts. Findings that several tools raise about one function are joined. A table lists every function that can change state, with its caller check, tested lines, unnoticed changes and findings.

Options for `scan`:

- `--quick` leaves out mutation, fuzz and medusa.
- `--only CHECK ...` runs the named checks.
- `--files FILE ...` limits mutation to those files. Use it on a large project.
- `--budget SECONDS` limits each check. The default is 300.
- `--fail-on SEVERITY` sets the exit code for CI.

Exit codes: 0 done, 1 finding at or above `--fail-on`, 2 could not run, 3 some check gave no full result.

## Settling a bug and its fix

Write a test that passes only while the bug exists, with imports as if it were in the test folder. `verify` runs it on a copy of the project. With `--fix` it applies the patch and requires three things: the attack stops working, the suite still passes, and no contract goes over the size limit.

Try it on the example, which has three planted bugs:

```
solprobe scan examples/vault
solprobe verify examples/vault examples/vault/poc/VaultPoC.t.sol --fix examples/vault/fix.patch
```

A fix that `holds` stopped that one test. It can still leave another way in.

## Limits

- `access` reads Solidity, not intent. It treats any `caller()` in assembly as a check, and it misses an open write to roles kept in structs inside mappings, as in OpenZeppelin's AccessControl.
- Nothing here finds economic attacks, price manipulation or wrong business rules by itself. Those need invariants written for the project, or a person.
- Its detection rate has not been measured against published audits yet.
- Mutation compiles and reruns the suite for each edit, with 64 runs per fuzz test and 16 per invariant. One file with 85 edits and a suite of 600 tests took 9 minutes on a 10-core laptop. A file that does not finish within `--budget` gives no result, and the report names it.
- Some unnoticed changes are harmless, such as `++i` turned into `i++`. Read them before writing a test.
- Overloads of one function are told apart by line, as in `transfer@42`.
- Hardhat projects are not supported.

## Untrusted projects

Building and testing a project runs its code. Checks run on temporary copies, and a project with `ffi = true` is refused unless you pass `--allow-ffi`. Neither is a sandbox. Use a container for code you do not trust.

## With an AI assistant

`skills/solprobe/SKILL.md` describes a review that starts from the report and only counts a bug when `verify` confirms it. The command line tool uses no model.

## License

MIT. Slither, medusa and the other tools are separate programs with their own licenses.
