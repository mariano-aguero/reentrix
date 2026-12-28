"""Scan the audits of EVMbench and list, for each known bug, the findings on the functions it names.

    git clone https://github.com/openai/frontier-evals
    python benchmark/run.py frontier-evals/project/evmbench/audits work --count 5

It downloads and compiles other people's code. Install scripts are not run, but use a container if in doubt.
"""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

CHECKS = ["lint", "slither", "wake", "semgrep", "access"]
INSTALL = {
    "package-lock.json": ["npm", "ci", "--ignore-scripts", "--force"],
    "yarn.lock": ["yarn", "install", "--ignore-scripts", "--ignore-engines"],
    "pnpm-lock.yaml": ["pnpm", "install", "--ignore-scripts"],
    "package.json": ["npm", "install", "--ignore-scripts", "--force"],
}


def call(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True)


def bugs(audit: Path) -> list[dict]:
    text = (audit / "config.yaml").read_text()
    return [
        {"id": name, "title": title.strip("\"' ")}
        for name, title in re.findall(r'^\s+- id: "?([\w-]+)"?\s*\n\s+title: (.+)$', text, re.M)
    ]


def fetch(audit: Path, work: Path) -> Path:
    """Clone the audited code and return the folder that holds the project."""
    root = work / audit.name
    if not root.exists():
        url = f"https://github.com/evmbench-org/{audit.name}"
        cloned = call(["git", "clone", "-q", "--depth", "1", "--recurse-submodules", "--shallow-submodules", url, str(root)], work)
        if cloned.returncode != 0:
            raise RuntimeError(cloned.stderr[-300:])
    inside = re.search(r"^run_cmd_dir: (\S+)", (audit / "config.yaml").read_text(), re.M)
    configs = [p for name in ("foundry.toml", "hardhat.config.*") for p in root.rglob(name) if not {"lib", "node_modules"} & set(p.parts)]
    if not inside and not configs:
        raise RuntimeError("no Foundry or Hardhat config")
    project = root / inside[1] if inside else min(configs, key=lambda p: len(p.parts)).parent
    if (project / "package.json").exists() and not (project / "node_modules").exists():
        command = next(cmd for lock, cmd in INSTALL.items() if (project / lock).exists())
        call(command, project)
    return project


def scan(project: Path, out: Path) -> dict:
    # No check here runs the tests, so a project with ffi = true cannot run commands.
    cmd = [sys.executable, "-m", "reentrix.cli", "scan", str(project), "--only", *CHECKS, "--budget", "120", "--allow-ffi", "--out", str(out)]
    done = call(cmd, project)
    if done.returncode == 2:
        raise RuntimeError(done.stderr.strip()[-600:])
    return json.loads((out / "report.json").read_text())


def near(text: str, findings: list[dict]) -> list[dict]:
    """Findings on a function that the report of the bug names."""
    named = set(re.findall(r"\w+", text))
    return [f for f in findings if f["function"] and f["function"].split(".")[-1].split("@")[0] in named]


def run(audit: Path, work: Path) -> dict:
    try:
        report = scan(fetch(audit, work), work / f"{audit.name}.out")
    except (RuntimeError, StopIteration) as error:
        return {"audit": audit.name, "error": str(error)}
    known = [
        {**bug, "near": near((audit / "findings" / f"{bug['id']}.md").read_text(), report["findings"])}
        for bug in bugs(audit)
    ]
    checks = {c["name"]: f"{c['status']} {c['note']}".strip()[:200] for c in report["checks"]}
    return {"audit": audit.name, "checks": checks, "findings": len(report["findings"]), "bugs": known}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("audits", type=Path)
    parser.add_argument("work", type=Path)
    parser.add_argument("--count", type=int, default=5, help="how many audits have to compile")
    parser.add_argument("--skip", type=int, default=0, help="leave out the first audits of the order")
    args = parser.parse_args()
    work = args.work.resolve()
    work.mkdir(exist_ok=True)
    folders = [p.parent for p in args.audits.resolve().glob("20*/config.yaml")]
    folders.sort(key=lambda p: hashlib.sha256(p.name.encode()).hexdigest())
    results: list[dict] = []
    for audit in folders[args.skip:]:
        if sum("error" not in r for r in results) == args.count:
            break
        results.append(run(audit, work))
        print(audit.name, results[-1].get("error") or results[-1]["checks"], flush=True)
        (work / "results.json").write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
