import json
from dataclasses import asdict
from pathlib import Path

from .model import SEVERITIES, CheckRun, Finding
from .project import Project

# Names that different tools give to the same problem.
SAME_PROBLEM = {
    "unchecked-transfer": "erc20-unchecked-transfer",
    "reentrancy-no-eth": "reentrancy",
    "reentrancy-eth": "reentrancy",
    "reentrancy-benign": "reentrancy",
    "unsafe-erc20-call": "erc20-unchecked-transfer",
    "transfer-return-value-not-checked": "erc20-unchecked-transfer",
    "unprotected-privileged-setter": "open-authority-write",
    "unchecked-return-value": "unused-return",
    "msg-value-in-loop": "msg-value-loop",
    "struct-mapping-deletion": "mapping-deletion",
    "block-timestamp": "timestamp",
    "events-access": "missing-events-access-control",
    "events-maths": "missing-events-arithmetic",
}


def group(findings: list[Finding]) -> list[dict]:
    """Join reports of one problem in one function, whichever line each tool points at."""
    groups: dict[tuple, dict] = {}
    for finding in sorted(findings, key=lambda f: SEVERITIES.index(f.severity)):
        rule = SAME_PROBLEM.get(finding.rule, finding.rule)
        # Without a function, two lines of one file are two problems.
        place = finding.function or (finding.line, finding.message)
        entry = groups.setdefault((rule, finding.file, place), {**asdict(finding), "rule": rule, "tools": []})
        if finding.tool not in entry["tools"]:
            entry["tools"].append(finding.tool)
    for entry in groups.values():
        del entry["tool"]
    return list(groups.values())


def build(project: Project, runs: list[CheckRun]) -> dict:
    by_name = {run.name: run for run in runs}
    findings = [finding for run in runs for finding in run.findings]
    for finding in findings:
        finding.function = finding.function or project.function_at(finding.file, finding.line)
    grouped = group(findings)
    return {
        "project": project.root.name,
        "checks": [
            {"name": r.name, "status": r.status, "findings": len(r.findings), "seconds": round(r.seconds, 1), "note": r.note}
            for r in runs
        ],
        "findings": grouped,
        "functions": function_map(project, by_name, grouped),
        "fuzzed": by_name["fuzz"].data.get("fuzzed", []) if "fuzz" in by_name else [],
        "survivors": by_name["mutation"].data.get("survivors", []) if "mutation" in by_name else [],
    }


def function_map(project: Project, runs: dict[str, CheckRun], findings: list[dict]) -> list[dict]:
    """One row per function that can change state, the ones needing attention first."""
    empty = CheckRun("")
    covered = runs.get("coverage", empty).data.get("functions")
    mutation = runs.get("mutation", empty)
    unchecked = runs.get("access", empty).data.get("unchecked")
    rows = []
    for function in project.functions:
        if not function.is_entry:
            continue
        label = function.label
        hits = (covered or {}).get(label, {"lines": [0, 0], "branches": [0, 0]})
        measured = "survivors" in mutation.data and function.file in mutation.data["measured"]
        rows.append({
            "function": label,
            "file": function.file,
            "line": function.start,
            "caller_check": None if unchecked is None else label not in unchecked,
            "lines": hits["lines"] if covered is not None else None,
            "branches": hits["branches"] if covered is not None else None,
            "unnoticed_changes": sum(s["function"] == label for s in mutation.data["survivors"]) if measured else None,
            "findings": sum(f["function"] == label for f in findings),
        })
    return sorted(rows, key=attention, reverse=True)


def attention(row: dict) -> tuple:
    hit, total = row["lines"] or (0, 0)
    missed = 1 - hit / total if total else 0
    return row["findings"], missed, row["unnoticed_changes"] or 0


def cell(text) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def table(header: list[str], rows: list[list]) -> list[str]:
    lines = [header, ["---"] * len(header), *rows]
    return [f"| {' | '.join(cell(value) for value in line)} |" for line in lines] + [""]


def share(counter: list[int] | None) -> str:
    if counter is None:
        return "not measured"
    return f"{counter[0]}/{counter[1]}" if counter[1] else "none"


def markdown(report: dict) -> str:
    counts = {s: sum(f["severity"] == s for f in report["findings"]) for s in SEVERITIES}
    out = [f"# Security checks: {report['project']}", ""]
    out += [", ".join(f"{count} {severity}" for severity, count in counts.items()) + ".", ""]
    incomplete = [c["name"] for c in report["checks"] if c["status"] not in ("ran", "skipped")]
    if incomplete:
        out += [f"Incomplete: {', '.join(incomplete)} gave no full result, so their silence means nothing.", ""]
    out += ["These are leads from automated checks. Read the code before acting on one, and do not read a short list as proof of safety.", ""]

    out += ["## Checks", ""]
    out += table(
        ["Check", "Status", "Findings", "Seconds", "Note"],
        [[c["name"], c["status"], c["findings"], c["seconds"], c["note"]] for c in report["checks"]],
    )
    out += ["## Findings", ""]
    for severity in SEVERITIES:
        found = [f for f in report["findings"] if f["severity"] == severity]
        if not found:
            continue
        out += [f"### {severity.capitalize()}", ""]
        rows = [[f] for f in found] if severity == "high" else by_rule(found)
        out += table(
            ["Rule", "Count", "Where", "What", "Reported by"],
            [
                [
                    row[0]["rule"], len(row), "<br>".join(place(f) for f in row),
                    min((f["message"] for f in row), key=len),
                    ", ".join(sorted({tool for f in row for tool in f["tools"]})),
                ]
                for row in rows
            ],
        )
    out += ["## Functions that change state", ""]
    out += ["Sorted by findings, then by untested lines. An unnoticed change is an edit to the code that no test caught.", ""]
    out += table(
        ["Function", "Checks the caller", "Lines tested", "Branches tested", "Unnoticed changes", "Findings"],
        [
            [
                f"{r['function']} ({r['file']}:{r['line']})",
                {None: "not measured", True: "yes", False: "no"}[r["caller_check"]],
                share(r["lines"]), share(r["branches"]),
                "not measured" if r["unnoticed_changes"] is None else r["unnoticed_changes"],
                r["findings"],
            ]
            for r in report["functions"]
        ],
    )
    if report["fuzzed"]:
        out += ["## Calls made by the fuzzer", ""]
        out += ["A rule says nothing about a function that hardly ever succeeded.", ""]
        out += table(["Function", "Calls", "Succeeded"], [[f["function"], f["calls"], f["succeeded"]] for f in report["fuzzed"]])
    if report["survivors"]:
        out += ["## Changes no test noticed", ""]
        out += table(
            ["Where", "Function", "Change"],
            [[f"{s['file']}:{s['line']}", s["function"], f"`{s['change']}`"] for s in report["survivors"]],
        )
    return "\n".join(out)


def by_rule(findings: list[dict]) -> list[list[dict]]:
    """The same answer often settles every case of a rule, so they are read together."""
    rules: dict[str, list[dict]] = {}
    for finding in findings:
        rules.setdefault(finding["rule"], []).append(finding)
    return sorted(rules.values(), key=len)


def place(finding: dict) -> str:
    where = f"{finding['file']}:{finding['line']}" if finding["line"] else finding["file"]
    return " ".join(filter(None, (finding["function"], f"({where})" if where else "")))


def write(report: dict, folder: Path) -> None:
    (folder / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    (folder / "report.md").write_text(markdown(report))
