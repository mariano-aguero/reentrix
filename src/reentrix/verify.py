"""Settles suspected bugs with tests, and proposed fixes with the same tests plus the suite."""

import subprocess
from pathlib import Path

from .project import BUILD, Project
from .quality import failing, outcomes, smells
from .shell import CheckError, run

SIZE_LIMIT = 24_576
NO_FIX = Path("-")
INVARIANTS = "^(invariant|statefulFuzz)"


def verify(project: Project, fixes: list[Path], budget: float, skip_invariants: bool = False) -> list[dict]:
    """`fixes` is empty, one patch for every proof, or one patch (or NO_FIX) for each."""
    root = project.copy("verify")
    left_out = _invariants(root, budget) if skip_invariants else []
    filters = _without_invariants(root) if left_out else []
    before, suite = _tests(project, root, budget, filters)
    sizes = _oversized(project, root, budget)
    empty = _empty_tests(project, budget)
    results = {proof: _settle(proof, before[proof], empty, left_out) for proof in project.proofs}

    by_fix: dict[Path, list[str]] = {}
    for proof, fix in zip(project.proofs, fixes * len(project.proofs) if len(fixes) == 1 else fixes):
        if results[proof]["proof"] == "confirmed" and fix != NO_FIX:
            by_fix.setdefault(fix.resolve(), []).append(proof)
    for number, (fix, proofs) in enumerate(by_fix.items()):
        try:
            patched = _apply(project, f"fix{number}", fix, budget)
            after, suite_after = _tests(project, patched, budget, filters)
            grown = _oversized(project, patched, budget) - sizes
        except CheckError as error:
            for proof in proofs:
                results[proof].update(fix="not judged", reasons=[error.note])
            continue
        broken = [f"the fix breaks {name}" for name in sorted(failing(suite_after) - failing(suite))]
        broken += [f"{name} is no longer run" for name in sorted(set(suite) - set(suite_after))]
        broken += [f"{name} is {size:,} bytes, over the {SIZE_LIMIT:,} limit" for name, size in sorted(grown)]
        for proof in proofs:
            reasons = _still_works(before[proof], after[proof]) + broken
            results[proof].update(fix="rejected" if reasons else "holds", reasons=reasons)
            if left_out:
                results[proof]["not_run"] = left_out
    return list(results.values())


def _settle(proof: str, tests: dict, empty: list, left_out: list[str]) -> dict:
    reasons = [f"{name} was left out, so write it as a test" for name in left_out if name.startswith(f"{proof}:")]
    reasons += [f"{name}: {r['status']} {r.get('reason') or ''}".strip() for name, r in tests.items() if r["status"] != "Success"]
    reasons += [f"{finding.function}: {finding.message}" for finding in empty if finding.file == proof]
    if not tests or reasons:
        return {"file": proof, "proof": "not confirmed", "reasons": reasons or ["the file has no tests"]}
    return {"file": proof, "proof": "confirmed", "tests": sorted(tests)}


def _still_works(before: dict, after: dict) -> list[str]:
    reasons = [f"the attack still works: {name}" for name in sorted(set(after) - failing(after))]
    if set(after) != set(before):
        reasons.insert(0, "the proof could not run after the fix, so it says nothing about it")
    return reasons


def _apply(project: Project, name: str, fix: Path, budget: float) -> Path:
    root = project.copy(name)
    patched = subprocess.run(["patch", "-p1", "--batch", "-i", str(fix)], cwd=root, capture_output=True, text=True)
    if patched.returncode != 0:
        raise CheckError("failed", f"the patch does not apply: {patched.stdout.strip()}")
    built = run(["forge", "build", *BUILD], root, budget)
    if built.code != 0:
        raise CheckError("failed", f"the project does not compile with the fix:\n{built.stderr[-2000:]}")
    return root


def _invariants(root: Path, budget: float) -> list[str]:
    listed = run(["forge", "test", "--list", "--json", "--match-test", INVARIANTS, *BUILD], root, budget).json()
    return sorted(f"{file}:{contract}.{name}" for file, found in listed.items() for contract, names in found.items() for name in names)


def _without_invariants(root: Path) -> list[str]:
    """The option replaces the project's own no_match_test, so keep that one too."""
    own = run(["forge", "config", "--json"], root, 60).json().get("no_match_test")
    return ["--no-match-test", f"{INVARIANTS}|({own})" if own else INVARIANTS]


def _tests(project: Project, root: Path, budget: float, filters: list[str]) -> tuple[dict[str, dict], dict]:
    """Run everything once: the results of each proof, and those of the project's own suite."""
    proofs, suite = {proof: {} for proof in project.proofs}, {}
    for name, result in outcomes(run(["forge", "test", "--json", *filters, *BUILD], root, budget, project.fork).json()).items():
        proofs.get(name.partition(":")[0], suite)[name] = result
    return proofs, suite


def _empty_tests(project: Project, budget: float) -> list:
    """A proof that asserts nothing would pass with or without the bug."""
    return [f for f in smells(project, budget).findings if f.rule in ("test-without-check", "check-always-true")]


def _oversized(project: Project, root: Path, budget: float) -> set[tuple[str, int]]:
    own = {contract["name"] for _, _, contract in project.contracts()}
    sizes = run(["forge", "build", "--sizes", "--json", *BUILD], root, budget).json()
    return {(n, s["runtime_size"]) for n, s in sizes.items() if n in own and s["runtime_size"] > SIZE_LIMIT}
