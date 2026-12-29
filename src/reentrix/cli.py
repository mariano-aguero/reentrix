import argparse
import json
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import hardhat, quality, report, scanners
from .access import access
from .accounts import accounts
from .model import SEVERITIES, CheckRun
from .project import Project
from .shell import CheckError, run
from .tools import doctor, setup
from .verify import NO_FIX, verify

QUICK = {
    "suite": quality.suite,
    "lint": scanners.lint,
    "slither": scanners.slither,
    "wake": scanners.wake,
    "semgrep": scanners.semgrep,
    "workflows": scanners.workflows,
    "secrets": scanners.secrets,
    "dependencies": scanners.dependencies,
    "access": access,
    "accounts": accounts,
    "smells": quality.smells,
    "coverage": quality.coverage,
    "brutalize": quality.brutalize,
    "symbolic": quality.symbolic,
    "fork": quality.fork,
}
# Each of these uses every core, so they run one at a time.
DEEP = {"mutation": quality.mutation, "fuzz": quality.fuzz, "medusa": quality.medusa, "necessist": quality.necessist}
CHECKS = {**QUICK, **DEEP}
NEED_TESTS = {"suite", "smells", "coverage", "brutalize", "symbolic", "fork", "mutation", "fuzz", "necessist"}


def execute(name: str, project: Project, budget: float) -> CheckRun:
    if name in NEED_TESTS and project.only_js_tests:
        return CheckRun(name, "skipped", "needs tests in Solidity, and this Hardhat project has none")
    started = time.monotonic()
    try:
        result = CHECKS[name](project, budget)
    except CheckError as error:
        result = CheckRun(name, error.status, error.note)
    except Exception as error:  # One broken check must not lose the results of the others.
        result = CheckRun(name, "failed", f"{type(error).__name__}: {error}")
    result.seconds = time.monotonic() - started
    print(f"{result.status:12} {name:13} {result.seconds:6.1f} s  {len(result.findings)} findings", file=sys.stderr)
    return result


def scan(project: Project, names: list[str], budget: float) -> list[CheckRun]:
    with ThreadPoolExecutor(max_workers=4) as pool:
        quick = list(pool.map(lambda n: execute(n, project, budget), [n for n in names if n in QUICK]))
    failed_tests = next((r.data.get("failing") for r in quick if r.name == "suite"), None)
    deep = []
    for name in (n for n in names if n in DEEP):
        if name == "mutation" and failed_tests:
            deep.append(CheckRun(name, "inconclusive", "needs a suite that passes"))
        else:
            deep.append(execute(name, project, budget))
    return quick + deep


def parse() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="reentrix", description="Security checks for Foundry and Hardhat projects.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="show which tools are installed")
    setup_cmd = commands.add_parser("setup", help="install the optional tools that are missing")
    setup_cmd.add_argument("--all", action="store_true", help="include Necessist, which compiles for minutes")
    setup_cmd.add_argument("--yes", action="store_true", help="install without asking")
    commands.add_parser("rules", help="download the semgrep rules (CC BY-NC-SA 4.0, no commercial use)")

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("project", type=Path, help="folder that holds foundry.toml or hardhat.config")
    common.add_argument("--budget", type=float, default=300, help="seconds each check may take (default 300)")
    common.add_argument("--allow-ffi", action="store_true", help="accept a project whose tests run shell commands")

    common.add_argument("--fork-url", help="node to run the tests against; your tests decide what it is asked")
    common.add_argument("--fork-block", type=int, help="block to use with --fork-url, so runs can be repeated")

    scan_cmd = commands.add_parser("scan", parents=[common], help="run the checks and write a report")
    scan_cmd.add_argument("--only", nargs="+", choices=CHECKS, metavar="CHECK", help=f"any of: {', '.join(CHECKS)}")
    scan_cmd.add_argument("--files", nargs="+", default=[], metavar="FILE", help="mutate only these files, as in src/Vault.sol")
    scan_cmd.add_argument("--quick", action="store_true", help=f"leave out {', '.join(DEEP)}")
    scan_cmd.add_argument("--out", type=Path, help="report folder (default <project>/.reentrix)")
    scan_cmd.add_argument("--fail-on", choices=SEVERITIES, help="exit 1 on a finding this severe or worse")

    verify_cmd = commands.add_parser("verify", parents=[common], help="settle suspected bugs, and their fixes, with tests")
    verify_cmd.add_argument("proofs", nargs="+", type=Path, metavar="proof", help="test that passes while the bug exists, written as if in the test folder")
    verify_cmd.add_argument("--fix", nargs="+", default=[], type=Path, help="patch to judge with the project's suite: one for every proof, or one for each in the same order, with - for none")
    verify_cmd.add_argument("--skip-invariants", action="store_true", help="leave out the invariants, which can be slow or fail at random; the result lists them")
    return parser.parse_args()


def main() -> int:
    args = parse()
    try:
        if args.command == "doctor":
            return doctor()
        if args.command == "setup":
            return setup(args.all, args.yes)
        if args.command == "rules":
            scanners.fetch_rules()
            print(f"{scanners.RULES}\nlicense: CC BY-NC-SA 4.0, no commercial use")
            return 0
        return work(args)
    except CheckError as error:
        print(f"error: {error.note}", file=sys.stderr)
        return 2


def check_files(proofs: list[Path], fixes: list[Path]) -> None:
    missing = [str(path) for path in proofs + fixes if path != NO_FIX and not path.is_file()]
    if missing:
        raise CheckError("failed", f"no such file, looking from {Path.cwd()}: {', '.join(missing)}")
    if len(fixes) not in (0, 1, len(proofs)):
        raise CheckError("failed", f"{len(fixes)} fixes for {len(proofs)} proofs: give one for all of them, or one for each")


def work(args: argparse.Namespace) -> int:
    root = args.project.resolve()
    if not (root / "foundry.toml").exists() and not hardhat.config_file(root):
        raise CheckError("failed", f"{root} has no foundry.toml or hardhat.config file")
    if args.command == "verify":
        check_files(args.proofs, args.fix)
    out = (args.out or root / ".reentrix") if args.command == "scan" else None
    if out:
        try:
            out.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise CheckError("failed", f"cannot write the report to {out}: {error.strerror}") from None
    if run(["forge", "config", "--json"], root, 60).json()["ffi"] and not args.allow_ffi:
        raise CheckError("failed", "this project sets ffi = true, so its tests can run any command here; read them, then pass --allow-ffi")
    with tempfile.TemporaryDirectory(prefix="reentrix-") as folder:
        # Tools print resolved paths, and macOS puts the temporary folder behind a link.
        project = Project(root, Path(folder).resolve(), args.budget, args.proofs if args.command == "verify" else [])
        if args.fork_url:
            project.fork["FOUNDRY_ETH_RPC_URL"] = args.fork_url
        if args.fork_block:
            project.fork["FOUNDRY_FORK_BLOCK_NUMBER"] = str(args.fork_block)
        if args.command == "verify":
            results = verify(project, args.fix, args.budget, args.skip_invariants)
            print(json.dumps(results if len(results) > 1 else results[0], indent=2))
            if any(result.get("fix") == "not judged" for result in results):
                return 2
            return int(any(result["proof"] != "confirmed" or result.get("fix") == "rejected" for result in results))
        unknown = [file for file in args.files if not (project.base / file).is_file()]
        if unknown:
            raise CheckError("failed", f"--files names files that are not in the project: {', '.join(unknown)}")
        project.focus = args.files
        names = args.only or [name for name in CHECKS if not (args.quick and name in DEEP)]
        result = report.build(project, scan(project, names, args.budget))
    report.write(result, out)
    print(out / "report.md")
    return status(result, args.fail_on)


def status(result: dict, fail_on: str | None) -> int:
    if fail_on:
        blocking = SEVERITIES[:SEVERITIES.index(fail_on) + 1]
        if any(finding["severity"] in blocking for finding in result["findings"]):
            return 1
    complete = all(check["status"] in ("ran", "skipped") for check in result["checks"])
    return 0 if complete else 3


if __name__ == "__main__":
    sys.exit(main())
