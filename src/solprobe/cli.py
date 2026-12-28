import argparse
import json
import shutil
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import quality, report, scanners
from .access import access
from .model import SEVERITIES, CheckRun
from .project import Project
from .shell import CheckError, run
from .verify import verify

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
    "smells": quality.smells,
    "coverage": quality.coverage,
    "brutalize": quality.brutalize,
    "symbolic": quality.symbolic,
    "fork": quality.fork,
}
# Each of these uses every core, so they run one at a time.
DEEP = {"mutation": quality.mutation, "fuzz": quality.fuzz, "medusa": quality.medusa, "necessist": quality.necessist}
CHECKS = {**QUICK, **DEEP}

TOOLS = {
    "forge": ("required", "https://getfoundry.sh (1.10 or later)"),
    "slither": ("slither", "uv tool install slither-analyzer"),
    "wake": ("wake", "uv tool install eth-wake"),
    "semgrep": ("semgrep, with `solprobe rules`", "uv tool install semgrep"),
    "zizmor": ("workflows", "uv tool install zizmor"),
    "necessist": ("necessist", "cargo install necessist --locked"),
    "gitleaks": ("secrets", "brew install gitleaks"),
    "osv-scanner": ("dependencies", "brew install osv-scanner"),
    "medusa": ("medusa, only with a medusa.json", "brew install medusa"),
    "z3": ("symbolic", "brew install z3"),
}


def doctor() -> int:
    for tool, (purpose, install) in TOOLS.items():
        found = shutil.which(tool)
        print(f"{'ok     ' if found else 'missing'} {tool:12} {purpose}{'' if found else f': {install}'}")
    if not shutil.which("forge"):
        return 2
    help_text = run(["forge", "test", "--help"], Path.cwd(), 60).stdout
    lacking = [flag for flag in ("--mutate", "--symbolic", "--brutalize") if flag not in help_text]
    if lacking:
        print(f"old     forge lacks {', '.join(lacking)}: run foundryup")
    return 2 if lacking else 0


def execute(name: str, project: Project, budget: float) -> CheckRun:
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
    parser = argparse.ArgumentParser(prog="solprobe", description="Security checks for Foundry projects.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="show which tools are installed")

    commands.add_parser("rules", help="download the semgrep rules (CC BY-NC-SA 4.0, no commercial use)")

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("project", type=Path, help="folder that holds foundry.toml")
    common.add_argument("--budget", type=float, default=300, help="seconds each check may take (default 300)")
    common.add_argument("--allow-ffi", action="store_true", help="accept a project whose tests run shell commands")

    common.add_argument("--fork-url", help="node to run the tests against; your tests decide what it is asked")
    common.add_argument("--fork-block", type=int, help="block to use with --fork-url, so runs can be repeated")

    scan_cmd = commands.add_parser("scan", parents=[common], help="run the checks and write a report")
    scan_cmd.add_argument("--only", nargs="+", choices=CHECKS, metavar="CHECK", help=f"any of: {', '.join(CHECKS)}")
    scan_cmd.add_argument("--files", nargs="+", default=[], metavar="FILE", help="mutate only these files, as in src/Vault.sol")
    scan_cmd.add_argument("--quick", action="store_true", help=f"leave out {', '.join(DEEP)}")
    scan_cmd.add_argument("--out", type=Path, help="report folder (default <project>/.solprobe)")
    scan_cmd.add_argument("--fail-on", choices=SEVERITIES, help="exit 1 on a finding this severe or worse")

    verify_cmd = commands.add_parser("verify", parents=[common], help="settle a suspected bug, and a fix, with a test")
    verify_cmd.add_argument("proof", type=Path, help="test that passes while the bug exists, written as if in the test folder")
    verify_cmd.add_argument("--fix", type=Path, help="patch to judge with the proof and the project's suite")
    return parser.parse_args()


def main() -> int:
    args = parse()
    try:
        if args.command == "doctor":
            return doctor()
        if args.command == "rules":
            scanners.fetch_rules()
            print(f"{scanners.RULES}\nlicense: CC BY-NC-SA 4.0, no commercial use")
            return 0
        return work(args)
    except CheckError as error:
        print(f"error: {error.note}", file=sys.stderr)
        return 2


def work(args: argparse.Namespace) -> int:
    root = args.project.resolve()
    if not (root / "foundry.toml").exists():
        raise CheckError("failed", f"{root} has no foundry.toml")
    out = (args.out or root / ".solprobe") if args.command == "scan" else None
    if out:
        try:
            out.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise CheckError("failed", f"cannot write the report to {out}: {error.strerror}") from None
    if run(["forge", "config", "--json"], root, 60).json()["ffi"] and not args.allow_ffi:
        raise CheckError("failed", "this project sets ffi = true, so its tests can run any command here; read them, then pass --allow-ffi")
    with tempfile.TemporaryDirectory(prefix="solprobe-") as folder:
        # Tools print resolved paths, and macOS puts the temporary folder behind a link.
        project = Project(root, Path(folder).resolve(), args.budget)
        if args.fork_url:
            project.fork["FOUNDRY_ETH_RPC_URL"] = args.fork_url
        if args.fork_block:
            project.fork["FOUNDRY_FORK_BLOCK_NUMBER"] = str(args.fork_block)
        if args.command == "verify":
            result = verify(project, args.proof, args.fix, args.budget)
            print(json.dumps(result, indent=2))
            return 0 if result["proof"] == "confirmed" and result.get("fix") != "rejected" else 1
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
