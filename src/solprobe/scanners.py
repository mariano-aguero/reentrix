"""Adapters for scanners that report problems in the code, its secrets and its dependencies."""

import json
import re
import shutil

from .model import CheckRun, Finding
from .project import Project
from .shell import CheckError, run

DEPENDENCY_DIRS = ("lib", "node_modules", "out", "cache")


def silenced(project: Project, marker: str) -> str:
    """Comments that hide results. A reader should know they exist."""
    sources = {function.file for function in project.functions}
    count = sum(len(re.findall(marker, (project.base / file).read_text(errors="replace"))) for file in sources)
    return f"{count} comments in the code hide results of this tool" if count else ""


def lint(project: Project, budget: float) -> CheckRun:
    root = project.copy("lint")
    findings = []
    for flag, severity in (("high", "high"), ("med", "medium"), ("low", "low")):
        output = run(["forge", "lint", "--json", "--severity", flag], root, budget)
        rows = [json.loads(line) for line in (output.stderr + output.stdout).splitlines() if line.startswith("{")]
        if output.code != 0 and not rows:
            raise CheckError("failed", output.stderr.strip()[-400:])
        for row in rows:
            span = next((s for s in row.get("spans", []) if s["is_primary"]), None)
            if span is None or not row.get("code"):
                continue
            file = project.relative(span["file_name"])
            if project.is_source(file):
                findings.append(Finding(
                    "forge lint", row["code"]["code"], severity, row["message"], file, span["line_start"],
                ))
    return CheckRun("lint", findings=findings, note=silenced(project, r"forge-lint:\s*disable"))


def slither(project: Project, budget: float) -> CheckRun:
    root = project.copy("slither")
    for folder in (project.config["out"], project.config["cache_path"]):
        shutil.rmtree(root / folder, ignore_errors=True)
    # Slither would also analyze tests kept inside the source folder, which can take minutes.
    built = run(["forge", "build", "--build-info", "--skip", "test", "script", "*/test/**", "*/mocks/**"], root, budget)
    if built.code != 0:
        raise CheckError("failed", built.stderr.strip()[-400:])
    cmd = ["slither", ".", "--ignore-compile", "--json", "-", "--exclude-informational", "--exclude-optimization", "--exclude-dependencies"]
    report = run(cmd, root, budget).json()
    if not report["success"]:
        raise CheckError("failed", str(report["error"])[-400:])
    findings = []
    for row in report["results"].get("detectors", []):
        # The first element is the subject; a function there covers the whole body.
        places = [e["source_mapping"] for e in row["elements"] if e["source_mapping"].get("lines")]
        place = places[0] if places else {"filename_relative": "", "lines": [0]}
        file = project.relative(place["filename_relative"])
        if project.is_source(file):
            message = " ".join(row["description"].split())
            findings.append(Finding(
                "slither", row["check"], row["impact"].lower(), message, file, place["lines"][0],
            ))
    return CheckRun("slither", findings=findings, note=silenced(project, r"slither-disable"))


def secrets(project: Project, budget: float) -> CheckRun:
    cmd = ["gitleaks", "dir", ".", "--no-banner", "--redact", "--report-format", "json", "--report-path", "-"]
    rows = run(cmd, project.root, budget).json()
    kept = [row for row in rows if not set(DEPENDENCY_DIRS) & set(row["File"].split("/")[:-1])]
    findings = [
        Finding("gitleaks", row["RuleID"], "high", row["Description"], row["File"], row["StartLine"])
        for row in kept
    ]
    return CheckRun("secrets", findings=findings, note=_left_out(len(rows) - len(kept)))


def _left_out(count: int) -> str:
    return f"{count} results inside dependency folders left out" if count else ""


def dependencies(project: Project, budget: float) -> CheckRun:
    cmd = ["osv-scanner", "scan", "source", "-r", ".", "--format", "json"]
    for folder in DEPENDENCY_DIRS:
        cmd += ["--x-exclude", folder]
    output = run(cmd, project.root, budget)
    if output.code == 128:
        return CheckRun("dependencies", "skipped", "no lockfile outside the dependency folders")
    findings = []
    for result in output.json()["results"]:
        file = project.relative(result["source"]["path"])
        for entry in result["packages"]:
            package = entry["package"]
            for group in entry.get("groups", []):
                score = float(group.get("max_severity") or 0)
                severity = "high" if score >= 7 else "medium" if score >= 4 else "low"
                message = f"{package['name']} {package['version']} (CVSS {score or 'not given'})"
                findings.append(Finding("osv-scanner", group["ids"][0], severity, message, file))
    return CheckRun("dependencies", findings=findings)
