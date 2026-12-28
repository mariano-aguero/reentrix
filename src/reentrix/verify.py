"""Settles a suspected bug with a test, and a proposed fix with the same test plus the suite."""

import shutil
import subprocess
import tempfile
from pathlib import Path

from .project import Project
from .quality import failing, outcomes, smells
from .shell import CheckError, run

SIZE_LIMIT = 24_576


def verify(project: Project, proof: Path, fix: Path | None, budget: float) -> dict:
    root = project.copy("verify")
    target = f"{project.test}{proof.name}"
    if (root / target).exists() and not (project.root / target).samefile(proof):
        raise CheckError("failed", f"{target} already exists in the project; rename the proof")
    suite_before = _tests(root, budget, project.fork, "--no-match-path", target)
    sizes_before = _oversized(project, root, budget)
    if (root / target).resolve() != proof.resolve():
        (root / target).parent.mkdir(exist_ok=True)
        shutil.copy(proof, root / target)
    before = _tests(root, budget, project.fork, "--match-path", target)
    reasons = [f"{name}: {result['status']} {result.get('reason') or ''}".strip() for name, result in before.items() if result["status"] != "Success"]
    reasons += _empty_tests(root, target, budget)
    if not before or reasons:
        return {"proof": "not confirmed", "reasons": reasons or ["the file has no tests"]}
    result = {"proof": "confirmed", "tests": sorted(before)}
    if fix is None:
        return result

    patched = subprocess.run(
        ["patch", "-p1", "--batch", "-i", str(fix.resolve())], cwd=root, capture_output=True, text=True,
    )
    if patched.returncode != 0:
        raise CheckError("failed", f"the patch does not apply: {patched.stdout.strip()}")
    after = _tests(root, budget, project.fork, "--match-path", target)
    suite_after = _tests(root, budget, project.fork, "--no-match-path", target)
    reasons = []
    if set(after) != set(before):
        reasons.append("the proof could not run after the fix, so it says nothing about it")
    reasons += [f"the attack still works: {name}" for name in sorted(set(after) - failing(after))]
    reasons += [f"the fix breaks {name}" for name in sorted(failing(suite_after) - failing(suite_before))]
    reasons += [f"{name} is no longer run" for name in sorted(set(suite_before) - set(suite_after))]
    reasons += [f"{name} is {size:,} bytes, over the {SIZE_LIMIT:,} limit" for name, size in (_oversized(project, root, budget) - sizes_before)]
    return {**result, "fix": "rejected" if reasons else "holds", "reasons": reasons}


def _tests(root: Path, budget: float, fork: dict, *selection: str) -> dict:
    return outcomes(run(["forge", "test", "--json", *selection], root, budget, fork).json())


def _empty_tests(root: Path, target: str, budget: float) -> list[str]:
    """A proof that asserts nothing would pass with or without the bug."""
    with tempfile.TemporaryDirectory(prefix="reentrix-") as folder:
        tests = smells(Project(root, Path(folder).resolve(), budget), budget).findings
    rules = ("test-without-check", "check-always-true")
    return [f"{t.function}: {t.message}" for t in tests if t.file == target and t.rule in rules]


def _oversized(project: Project, root: Path, budget: float) -> set[tuple[str, int]]:
    own = {contract["name"] for _, _, contract in project.contracts()}
    sizes = run(["forge", "build", "--sizes", "--json"], root, budget).json()
    return {(n, s["runtime_size"]) for n, s in sizes.items() if n in own and s["runtime_size"] > SIZE_LIMIT}
