"""End to end: the tool runs on small projects with known problems and must report those, and only those."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).parent.parent
VAULT = ROOT / "examples/vault"
PROJECTS = ROOT / "tests/projects"


def solprobe(*args) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "solprobe.cli", *map(str, args)], capture_output=True, text=True)


def scan(project: Path, *args) -> tuple[int, dict]:
    with tempfile.TemporaryDirectory() as out:
        done = solprobe("scan", project, "--out", out, "--budget", "40", *args)
        report = Path(out, "report.json")
        if not report.exists():
            raise AssertionError(done.stderr)
        return done.returncode, json.loads(report.read_text())


def found(report: dict, tool: str = "solprobe") -> set[tuple[str, str]]:
    return {(f["function"], f["rule"]) for f in report["findings"] if tool in f["tools"]}


def patched_vault(folder: str, patch: Path) -> Path:
    copy = Path(folder, "vault")
    subprocess.run(["cp", "-R", str(VAULT), str(copy)], check=True)
    subprocess.run(["patch", "-p1", "-s", "-i", str(patch)], cwd=copy, check=True)
    return copy


class Vault(unittest.TestCase):
    expected = {(b["function"], b["rule"]) for b in json.loads((ROOT / "examples/expected.json").read_text())}

    def test_finds_every_planted_bug(self):
        code, report = scan(VAULT, "--fail-on", "high")
        self.assertEqual(code, 1)
        self.assertLessEqual(self.expected, {(f["function"], f["rule"]) for f in report["findings"]})
        self.assertIn("check_fee", (VAULT / "test/Vault.t.sol").read_text())
        checks = {c["name"]: c["status"] for c in report["checks"]}
        self.assertEqual(checks["symbolic"], "ran")
        self.assertEqual(checks["mutation"], "ran")
        self.assertTrue(any(s["function"] == "Vault.setOwner" for s in report["survivors"]))
        withdraw = next(r for r in report["functions"] if r["function"] == "Vault.withdraw")
        self.assertEqual(withdraw["lines"], [6, 6])

    def test_reports_none_of_them_after_the_fix(self):
        with tempfile.TemporaryDirectory() as folder:
            _, report = scan(patched_vault(folder, VAULT / "fix.patch"), "--only", "lint", "slither", "access")
        self.assertFalse(self.expected & {(f["function"], f["rule"]) for f in report["findings"]})


class Verify(unittest.TestCase):
    proof = VAULT / "poc/VaultPoC.t.sol"

    def verify(self, *args) -> tuple[int, dict]:
        done = solprobe("verify", *args)
        return done.returncode, json.loads(done.stdout)

    def test_good_fix_holds(self):
        code, result = self.verify(VAULT, self.proof, "--fix", VAULT / "fix.patch")
        self.assertEqual((code, result["proof"], result["fix"]), (0, "confirmed", "holds"))

    def test_fix_that_breaks_the_suite_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            patch = Path(folder, "bad.patch")
            # Blocks the attacks by blocking every withdrawal.
            text = (VAULT / "fix.patch").read_text()
            patch.write_text(text.replace("+        balanceOf[msg.sender] -= amount;", '+        revert("closed");'))
            code, result = self.verify(VAULT, self.proof, "--fix", patch)
        self.assertEqual((code, result["fix"]), (1, "rejected"))
        self.assertIn("the fix breaks", result["reasons"][0])

    def test_proof_that_fails_is_not_confirmed(self):
        with tempfile.TemporaryDirectory() as folder:
            fixed = patched_vault(folder, VAULT / "fix.patch")
            code, result = self.verify(fixed, self.proof)
        self.assertEqual((code, result["proof"]), (1, "not confirmed"))


    def test_proofs_that_prove_nothing_are_not_confirmed(self):
        for body in ("", "vm.skip(true);"):
            with self.subTest(body=body), tempfile.TemporaryDirectory() as folder:
                proof = Path(folder, "Empty.t.sol")
                proof.write_text(
                    "pragma solidity ^0.8.20; interface Vm { function skip(bool) external; }"
                    "contract Empty { Vm vm = Vm(0x7109709ECfa91a80626fF3989D68f67F5b1DD12D);"
                    "function test_nothing() public { %s } }" % body
                )
                code, result = self.verify(VAULT, proof)
                self.assertEqual((code, result["proof"]), (1, "not confirmed"))


class Access(unittest.TestCase):
    def test_reports_open_functions_and_no_guarded_one(self):
        _, report = scan(PROJECTS / "access", "--only", "access")
        self.assertEqual(found(report), {
            ("Open.openSetFee", "inconsistent-guard"),
            ("Open.openAddKeeper", "open-authority-write"),
            ("Open.openTakeOwnership", "open-authority-write"),
            ("OpenNamespaced.openSetAdmin", "open-authority-write"),
            ("OpenNamespaced.openInitialize", "open-initializer"),
            ("OpenAfterBalance.openSetToken", "inconsistent-guard"),
            ("LostGuard.transferOwnership", "inconsistent-guard"),
        })


class Quality(unittest.TestCase):
    def test_weak_tests_and_broken_invariant(self):
        code, report = scan(PROJECTS / "quality", "--only", "suite", "smells", "mutation", "fuzz")
        self.assertEqual(found(report), {
            ("WeakTest.test_noCheck", "test-without-check"),
            ("WeakTest.test_anyRevert", "any-revert-accepted"),
            ("WeakTest.test_alwaysTrue", "check-always-true"),
            ("WeakTest.test_sameValue", "check-always-true"),
            ("WeakTest.test_mocked", "tested-code-is-mocked"),
        })
        source = (PROJECTS / "quality/test/Counter.t.sol").read_text().splitlines()
        for finding in report["findings"]:
            if finding["line"]:
                self.assertIn(finding["function"].split(".")[1], source[finding["line"] - 1])
        invariant = "test/Counter.t.sol:CounterInvariant.invariant_countStaysLow()"
        self.assertIn((invariant, "broken-property"), found(report, "forge test"))
        # Mutation means nothing on a failing suite, and an incomplete scan must not exit 0.
        self.assertEqual({c["name"]: c["status"] for c in report["checks"]}["mutation"], "inconclusive")
        self.assertEqual(code, 3)


class Deep(unittest.TestCase):
    def test_symbolic_and_dirty_memory(self):
        _, report = scan(PROJECTS / "deep", "--only", "symbolic", "brutalize")
        prefix = "test/Deep.t.sol:DeepTest."
        self.assertEqual(found(report, "forge test"), {
            (prefix + "check_half(uint256)", "broken-property"),
            (prefix + "test_dirty()", "breaks-with-dirty-memory"),
        })


class Safety(unittest.TestCase):
    def test_refuses_a_project_with_ffi(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "foundry.toml").write_text("[profile.default]\nffi = true\n")
            done = solprobe("scan", folder)
        self.assertEqual(done.returncode, 2)
        self.assertIn("ffi", done.stderr)

    def test_project_that_does_not_compile_is_an_error(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "foundry.toml").write_text("[profile.default]\nlibs = []\n")
            Path(folder, "src").mkdir()
            Path(folder, "src/A.sol").write_text("contract A { uint256 x = ; }")
            done = solprobe("scan", folder)
        self.assertEqual(done.returncode, 2)
        self.assertIn("does not compile", done.stderr)


if __name__ == "__main__":
    unittest.main()
