"""Adapters for scanners that report problems in the code, its secrets and its dependencies."""

import json
import os
import re
import shutil
from pathlib import Path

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
    cmd = ["slither", ".", "--compile-force-framework", "foundry", "--ignore-compile", "--foundry-out-directory", project.config["out"]]
    cmd += ["--json", "-", "--exclude-informational", "--exclude-optimization", "--exclude-dependencies"]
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


def wake(project: Project, budget: float) -> CheckRun:
    root = project.copy("wake")
    remappings = run(["forge", "remappings"], root, 60).stdout.split()
    # Wake compiles every Solidity file it can see, not only the contracts.
    own = Path(project.src).parts[0]
    others = [folder.name for folder in root.iterdir() if folder.is_dir() and folder.name != own]
    skipped = [*others, *project.config["libs"], project.test, project.config["script"], f"{project.src}test"]
    solc = project.config.get("solc") or ""
    pinned = f"target_version = {json.dumps(solc)}\n" if re.fullmatch(r"\d+\.\d+\.\d+", solc) else ""
    # Some contracts only compile with the optimizer on.
    optimizer = json.dumps(bool(project.config.get("optimizer")))
    via_ir = json.dumps(bool(project.config.get("via_ir")))
    (root / "wake.toml").write_text(
        f"[compiler.solc]\n{pinned}remappings = {json.dumps(remappings)}\nexclude_paths = {json.dumps(skipped)}\nvia_IR = {via_ir}\n"
        f"[compiler.solc.optimizer]\nenabled = {optimizer}\nruns = {project.config.get('optimizer_runs') or 200}\n"
    )
    output = run(["wake", "detect", "--export", "json", "all", project.src], root, budget)
    text = " ".join((output.stdout + output.stderr).split())
    report = root / ".wake/detections.json"
    # Wake reports nothing, and no error, for files its compiler list does not cover.
    if "unable to compile" in text or not report.exists():
        at = max(text.find("The maximum supported"), text.find("Error:"), 0)
        raise CheckError("failed", text[at:at + 300])
    findings = []
    for row in json.loads(report.read_text()):
        where = row["detection"]["location"]
        file = where["relative_path"]
        if row["impact"] in ("high", "medium", "low") and project.is_source(file):
            findings.append(Finding(
                "wake", row["detector_name"], row["impact"], row["detection"]["message"], file, where["start_line"],
            ))
    return CheckRun("wake", findings=findings)


RULES = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "reentrix/semgrep-smart-contracts"
RULES_URL = "https://github.com/Decurity/semgrep-smart-contracts"
RULES_COMMIT = "0c62bf6eff3807e931e1105dc8945bff60068803"


def fetch_rules() -> None:
    """Download the semgrep rules. They are not shipped here: their license forbids commercial use."""
    RULES.mkdir(parents=True, exist_ok=True)
    for args in (["init", "-q"], ["fetch", "-q", "--depth", "1", RULES_URL, RULES_COMMIT], ["checkout", "-q", RULES_COMMIT]):
        done = run(["git", *args], RULES, 120)
        if done.code != 0:
            raise CheckError("failed", done.stderr.strip())


def semgrep(project: Project, budget: float) -> CheckRun:
    rules = RULES / "solidity/security"
    if not rules.is_dir():
        raise CheckError("missing", "run `reentrix rules` first")
    cmd = ["semgrep", "scan", "--config", str(rules), "--json", "--quiet", "--metrics=off", "--disable-version-check"]
    # Its default ignore list skips folders by name, so files are passed one by one.
    files = sorted({function.file for function in project.functions})
    report = run([*cmd, "--no-git-ignore", *files], project.copy("semgrep"), budget).json()
    findings = []
    for row in report["results"]:
        if row["check_id"].endswith(".missing-assignment"):  # flags every variable declaration
            continue
        about = row["extra"]["metadata"]
        severity = str(about.get("impact") or "info").lower()
        if severity == "high" and about.get("confidence") == "LOW":
            severity = "medium"
        message = " ".join(row["extra"]["message"].split())
        findings.append(Finding(
            "semgrep", row["check_id"].split(".")[-1], severity, message, row["path"], row["start"]["line"],
        ))
    missed = len(files) - len(report["paths"]["scanned"])
    return CheckRun("semgrep", "inconclusive" if missed else "ran", f"{missed} files not read" if missed else "", findings)


def workflows(project: Project, budget: float) -> CheckRun:
    """GitHub Actions hold deploy keys and tokens, and are rarely part of a contract review."""
    if not (project.root / ".github").is_dir():
        return CheckRun("workflows", "skipped", "no .github folder")
    output = run(["zizmor", "--format", "json", "--offline", ".github"], project.root, budget)
    if "no inputs collected" in output.stderr:
        return CheckRun("workflows", "skipped", "no GitHub Actions in .github")
    findings: dict[tuple, Finding] = {}
    for row in output.json():
        severity = row["determinations"]["severity"].lower()
        if row["ignored"] or severity not in ("high", "medium", "low"):
            continue
        # The primary location is the problem itself; the others give context.
        place = next((p for p in row["locations"] if p["symbolic"]["kind"] == "Primary"), row["locations"][0])
        file = place["symbolic"]["key"]["Local"]["verbatim_path"]
        line = place["concrete"]["location"]["start_point"]["row"] + 1
        findings[row["ident"], file, line] = Finding("zizmor", row["ident"], severity, row["desc"], file, line)
    return CheckRun("workflows", findings=list(findings.values()), note="runs without network access")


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
    build_only = 0
    for result in output.json()["results"]:
        file = project.relative(result["source"]["path"])
        for entry in result["packages"]:
            package = entry["package"]
            # Hardhat itself pulls in hundreds of packages. Those without Solidity never reach the chain.
            if project.hardhat and not any((project.base / "node_modules" / package["name"]).rglob("*.sol")):
                build_only += len(entry.get("groups", []))
                continue
            for group in entry.get("groups", []):
                score = float(group.get("max_severity") or 0)
                severity = "high" if score >= 7 else "medium" if score >= 4 else "low"
                message = f"{package['name']} {package['version']} (CVSS {score or 'not given'})"
                findings.append(Finding("osv-scanner", group["ids"][0], severity, message, file))
    note = f"{build_only} more in packages without Solidity, which only affect the build; run osv-scanner to see them" if build_only else ""
    return CheckRun("dependencies", findings=findings, note=note)
