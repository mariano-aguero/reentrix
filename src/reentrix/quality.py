"""Checks on the test suite: does it pass, what does it reach, and would it notice a bug."""

import os
import re
import time

from .access import Analyzer
from .model import CheckRun, Finding
from .project import Project, walk
from .shell import CheckError, run

TEST_NAME = re.compile(r"^(test|invariant|statefulFuzz|check_|prove_)")
CHECK_NAME = re.compile(r"^(assert|require$|revert$|fail$|expect(Revert|PartialRevert|Emit|Call|SafeMemory))")
BROKEN = "Failure"


def outcomes(report: dict) -> dict[str, dict]:
    """Flatten forge's JSON to {"test/A.t.sol:ATest.test_x()": result}."""
    return {
        f"{suite}.{test}": result
        for suite, content in report.items()
        for name, joined in content["test_results"].items()
        for test, result in separate(name, joined).items()
    }


def separate(name: str, joined: dict) -> dict[str, dict]:
    """forge joins the invariants of a contract in one result, named after one of them."""
    states = joined.get("invariant_predicate_results")
    if not states:
        return {name: joined}
    examples = {f["name"]: f.get("counterexample") for f in joined.get("invariant_failures") or []}
    return {
        f"{state['name']}()": {
            **joined, "status": state["status"], "reason": state.get("reason"), "counterexample": examples.get(state["name"]),
        }
        for state in states
    }


def failing(results: dict[str, dict]) -> set[str]:
    return {name for name, result in results.items() if result["status"] == BROKEN}


def reason(result: dict) -> str:
    return str(result.get("reason") or "fails")


def suite(project: Project, budget: float) -> CheckRun:
    results = outcomes(run(["forge", "test", "--json"], project.copy("suite"), budget).json())
    if not results:
        return CheckRun("suite", "skipped", "the project has no tests")
    findings = [
        Finding("forge test", "failing-test", "medium", reason(results[name]), function=name)
        for name in sorted(failing(results))
    ]
    skipped = sum(result["status"] == "Skipped" for result in results.values())
    note = f"{len(results)} tests, {len(findings)} failing, {skipped} skipped"
    return CheckRun("suite", note=note, findings=findings, data={"failing": sorted(failing(results))})


def coverage(project: Project, budget: float) -> CheckRun:
    root = project.copy("coverage")
    cmd = ["forge", "coverage", "--report", "lcov", "--report-file", "reentrix.lcov"]
    report = root / "reentrix.lcov"
    note = ""
    output = run(cmd, root, budget)
    if not report.exists():
        output = run([*cmd, "--ir-minimum"], root, budget)
        note = "measured with --ir-minimum, so line numbers can be off"
    if not report.exists():
        raise CheckError("failed", (output.stderr or output.stdout).strip()[-400:])
    if output.code != 0:
        note = "some tests failed, so coverage is partial"
    return CheckRun("coverage", note=note, data={"functions": per_function(project, report.read_text())})


def per_function(project: Project, lcov: str) -> dict[str, dict]:
    totals: dict[str, dict] = {}
    file = ""
    for row in lcov.splitlines():
        kind, _, value = row.partition(":")
        if kind == "SF":
            file = project.relative(value)
        if kind not in ("DA", "BRDA"):
            continue
        fields = value.split(",")
        label = project.function_at(file, int(fields[0]))
        if not label:
            continue
        entry = totals.setdefault(label, {"lines": [0, 0], "branches": [0, 0]})
        counter = entry["lines" if kind == "DA" else "branches"]
        counter[0] += fields[-1] not in ("0", "-")
        counter[1] += 1
    return totals


def smells(project: Project, _budget: float) -> CheckRun:
    """Tests that pass without proving anything."""
    findings: dict[tuple, Finding] = {}
    count = 0
    for unit, file, contract in project.contracts(tests=True):
        if contract["contractKind"] != "contract" or contract["abstract"]:
            continue
        analyzer = Analyzer(unit, contract)
        for node in contract["nodes"]:
            if node["nodeType"] != "FunctionDefinition" or not TEST_NAME.match(node["name"]) or not node.get("body"):
                continue
            count += 1
            for rule, severity, message in judge(project, analyzer, file, node):
                line = project.lines(file, node)[0]
                name = f"{contract['name']}.{node['name']}"
                findings[file, name, rule] = Finding("reentrix", rule, severity, message, file, line, name)
    if not count:
        return CheckRun("smells", "skipped", "the project has no tests")
    return CheckRun("smells", note=f"{count} tests read", findings=list(findings.values()))


def judge(project: Project, analyzer: Analyzer, file: str, test: dict):
    names = called(analyzer, test, set())
    if not any(CHECK_NAME.match(name) for name in names) and not is_should_fail(test):
        yield "test-without-check", "low", "asserts nothing, so it only proves that the calls do not revert"
    for node in walk(test["body"]):
        if node["nodeType"] != "FunctionCall":
            continue
        name = node["expression"].get("memberName") or node["expression"].get("name")
        arguments = node["arguments"]
        if name == "expectRevert" and not arguments:
            yield "any-revert-accepted", "low", "a bare expectRevert also passes when the call fails for another reason"
        if name == "assertTrue" and arguments[0].get("value") == "true":
            yield "check-always-true", "medium", "assertTrue(true) can never fail"
        if name == "assertEq" and project.text(file, arguments[0]) == project.text(file, arguments[1]):
            yield "check-always-true", "medium", "compares a value with itself"
        if name in ("mockCall", "mockFunction") and mocks_own_code(project, analyzer, arguments[0]):
            yield "tested-code-is-mocked", "low", "replaces a contract of this project with a fixed answer"


def is_should_fail(test: dict) -> bool:
    return test["name"].startswith("testFail")


def called(analyzer: Analyzer, definition: dict, seen: set[int]) -> set[str]:
    """Names of everything a test calls, its own helpers included."""
    seen.add(definition["id"])
    names = set()
    for node in walk(definition["body"]):
        if node["nodeType"] == "RevertStatement":
            names.add("revert")
        if node["nodeType"] != "FunctionCall":
            continue
        names.add(node["expression"].get("memberName") or node["expression"].get("name") or "")
        target = analyzer.internal_target(node)
        if target and target["id"] not in seen:
            names |= called(analyzer, target, seen)
    return names


def mocks_own_code(project: Project, analyzer: Analyzer, target: dict) -> bool:
    own = {contract["name"] for _, _, contract in project.contracts() if contract["contractKind"] == "contract"}
    kinds = {node.get("typeDescriptions", {}).get("typeString") for node in walk(target)}
    return any(f"contract {name}" in kinds for name in own)


def mutation(project: Project, budget: float) -> CheckRun:
    """Change the code in small ways and list the changes no test notices."""
    files = project.focus or {function.file for function in project.functions if function.is_entry}
    # Smallest first: a file that does not finish yields nothing, so the short ones go before it.
    files = sorted(files, key=lambda file: (project.base / file).stat().st_size)
    root = project.copy("mutation")
    # Every job compiles and tests in parallel on its own, so one per core would swamp the machine.
    jobs = str(max((os.cpu_count() or 2) // 4, 1))
    cmd = ["forge", "test", "--json", "--fuzz-runs", "64", "--mutation-jobs", jobs]
    deadline = time.monotonic() + budget
    totals = dict.fromkeys(("total", "killed", "survived", "invalid", "timed_out"), 0)
    survivors, unfinished = [], []
    for file in files:
        left = deadline - time.monotonic()
        if left < 5:
            unfinished.append(file)
            continue
        try:
            report = run([*cmd, "--mutate", file], root, left, {"FOUNDRY_INVARIANT_RUNS": "16"}).json()
        except CheckError as error:
            if error.status != "timeout":
                raise
            unfinished.append(file)
            continue
        if "summary" not in report:
            raise CheckError("inconclusive", "mutation needs a test suite that passes")
        for key in totals:
            totals[key] += report["summary"][key]
        for path, mutants in report["survived_mutants"].items():
            for mutant in mutants:
                place = {"file": project.relative(path), "line": mutant["line"]}
                survivors.append({
                    **place, "function": project.function_at(**place),
                    "change": f"{one_line(mutant['original'])} -> {one_line(mutant['mutant'])}",
                })
    judged = totals["killed"] + totals["survived"]
    status = "ran" if judged and judged >= totals["timed_out"] and not unfinished else "inconclusive"
    note = f"{totals['killed']} of {judged} changes noticed by the tests"
    if totals["timed_out"]:
        note += f", {totals['timed_out']} timed out"
    if unfinished:
        note += f", not finished: {', '.join(unfinished)}; raise --budget or pick files with --files"
    return CheckRun("mutation", status, note, data={**totals, "survivors": survivors, "measured": [f for f in files if f not in unfinished]})


def one_line(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= 80 else text[:77] + "..."


def necessist(project: Project, budget: float) -> CheckRun:
    """Remove each line of the tests in turn. A test that still passes did not need it."""
    root = project.copy("necessist")
    cmd = ["necessist", "--framework", "foundry", "--no-sqlite", "--timeout", "30"]
    status, note = "ran", ""
    try:
        output = run(cmd, root, budget)
        text = output.stdout
        if output.code != 0 or "candidates in" not in text:
            raise CheckError("failed", (output.stderr or text).strip()[-400:])
    except CheckError as error:
        if error.status != "timeout":
            raise
        status, note, text = "inconclusive", f"{error.note}; results up to that point", error.partial
    findings = [
        Finding("necessist", "unneeded-test-line", "low", f"the test passes without {one_line(code)}", file, int(line))
        for file, line, code in re.findall(r"^(\S+\.sol):(\d+):\S+ `(.*)` passed$", text, re.M)
    ]
    if "nonbuildable" in text:
        status, note = "inconclusive", "some test files could not be instrumented"
    return CheckRun("necessist", status, note, findings)


def fork(project: Project, budget: float) -> CheckRun:
    """Run the suite on top of a live chain, where tokens and other contracts are the real ones."""
    if not project.fork:
        return CheckRun("fork", "skipped", "needs --fork-url")
    root = project.copy("fork")
    local = outcomes(run(["forge", "test", "--json"], root, budget).json())
    live = outcomes(run(["forge", "test", "--json"], root, budget, project.fork).json())
    if not live:
        return CheckRun("fork", "skipped", "the project has no tests")
    findings = [
        Finding("forge test", "fails-on-live-chain", "medium", reason(live[name]), function=name)
        for name in sorted(failing(live) - failing(local))
    ]
    block = project.fork.get("FOUNDRY_FORK_BLOCK_NUMBER")
    note = f"{len(live)} tests at " + (f"block {block}" if block else "the latest block, so another run can differ")
    return CheckRun("fork", note=note, findings=findings)


def has_tests(project: Project, prefix: str) -> bool:
    return any(
        node["nodeType"] == "FunctionDefinition" and re.match(prefix, node["name"])
        for _, _, contract in project.contracts(tests=True)
        for node in contract["nodes"]
    )


def fuzz(project: Project, budget: float) -> CheckRun:
    """Run the project's own invariants and fuzz tests for longer than its settings do."""
    prefix = "^(invariant|statefulFuzz|testFuzz)"
    if not has_tests(project, prefix):
        return CheckRun("fuzz", "skipped", "the project has no invariants or testFuzz functions")
    # Suites run side by side; the outer limit leaves room for compiling and shrinking.
    each = str(max(int(budget / 4), 5))
    cmd = ["forge", "test", "--json", "--match-test", prefix, "--fuzz-timeout", each]
    env = {"FOUNDRY_INVARIANT_TIMEOUT": each}
    results = outcomes(run(cmd, project.copy("fuzz"), budget, env).json())
    findings, calls, campaigns = [], 0, {}
    for name, result in results.items():
        calls += (result["kind"].get("Fuzz") or {}).get("runs", 0)
        # The invariants of a contract share one run, so each one repeats the same counts.
        campaigns[name.rpartition(".")[0]] = (result["kind"].get("Invariant") or {}).get("metrics") or {}
        if result["status"] != BROKEN:
            continue
        if name.endswith(".setUp()"):
            findings.append(Finding("forge test", "failing-test", "medium", reason(result), function=name))
        else:
            findings.append(Finding("forge test", "broken-property", "high", reason(result) + sequence(result), function=name))
    totals: dict[str, list[int]] = {}
    for metrics in campaigns.values():
        for target, metric in metrics.items():
            total = totals.setdefault(target, [0, 0])
            total[0] += metric["calls"]
            total[1] += metric["reverts"] + metric.get("discards", 0)
    fuzzed = []
    for target, (made, wasted) in sorted(totals.items()):
        fuzzed.append({"function": target, "calls": made, "succeeded": made - wasted})
        calls += made
        if made and wasted / made > 0.9:
            message = f"{wasted} of {made} calls revert or are discarded, so it is hardly tested"
            findings.append(Finding("reentrix", "fuzz-target-reverts", "low", message, function=target))
    return CheckRun("fuzz", note=f"{len(results)} properties, {calls:,} calls", findings=findings, data={"fuzzed": fuzzed})


def sequence(result: dict) -> str:
    """The calls that break an invariant, as forge shortened them."""
    _, steps = (result.get("counterexample") or {}).get("Sequence") or (0, [])
    return "".join(f"; {number}. {step['func_name']}({step['raw_args']})" for number, step in enumerate(steps, 1))


def medusa(project: Project, budget: float) -> CheckRun:
    if not (project.root / "medusa.json").exists():
        return CheckRun("medusa", "skipped", "no medusa.json in the project")
    seconds = max(int(budget / 2), 10)
    # With dynamic linking the test contracts deploy through a cheatcode medusa does not have.
    env = {"FOUNDRY_DYNAMIC_TEST_LINKING": "false"}
    output = run(["medusa", "fuzz", "--timeout", str(seconds), "--no-color"], project.copy("medusa"), budget, env)
    text = output.stdout + output.stderr
    failed = re.findall(r"\[FAILED\]\s*(.+)", text)
    if output.code not in (0, 7) or "no assertion, property" in text:
        raise CheckError("failed", text.strip()[-400:])
    findings = [Finding("medusa", "broken-property", "high", name.strip()) for name in failed]
    return CheckRun("medusa", findings=findings, note=f"{seconds} s")


def symbolic(project: Project, budget: float) -> CheckRun:
    """Prove check_ and prove_ functions for every input, within the solver's bounds."""
    if not has_tests(project, "^(check|prove)_"):
        return CheckRun("symbolic", "skipped", "the project has no check_ or prove_ functions")
    cmd = ["forge", "test", "--symbolic", "--json", "--match-test", "^(check|prove)_"]
    results = outcomes(run(cmd, project.copy("symbolic"), budget).json())
    states = {name: (result.get("symbolic") or {}).get("status") for name, result in results.items()}
    findings = [
        Finding("forge test", "broken-property", "high", reason(result), function=name)
        for name, result in results.items() if result["status"] == BROKEN and states[name] != "incomplete"
    ]
    proved = sum(state == "pass" for state in states.values())
    open_count = len(states) - proved - len(findings)
    status = "inconclusive" if open_count or not states else "ran"
    return CheckRun("symbolic", status, f"{proved} of {len(states)} hold within the bounds", findings)


def brutalize(project: Project, budget: float) -> CheckRun:
    """Run the suite with dirty memory, which exposes assembly that expects zeroes."""
    root = project.copy("brutalize")
    before = outcomes(run(["forge", "test", "--json"], root, budget).json())
    if not before:
        return CheckRun("brutalize", "skipped", "the project has no tests")
    after = outcomes(run(["forge", "test", "--brutalize", "--json"], root, budget).json())
    findings = [
        Finding("forge test", "breaks-with-dirty-memory", "medium", reason(after[name]), function=name)
        for name in sorted(failing(after) - failing(before))
    ]
    return CheckRun("brutalize", findings=findings)
