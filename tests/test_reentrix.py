"""End to end: the tool runs on small projects with known problems and must report those, and only those."""

import json
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from reentrix.model import Finding
from reentrix.report import group, markdown

ROOT = Path(__file__).parent.parent
VAULT = ROOT / "examples/vault"
PROJECTS = ROOT / "tests/projects"


def reentrix(*args) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "reentrix.cli", *map(str, args)], capture_output=True, text=True)


def scan(project: Path, *args) -> tuple[int, dict]:
    with tempfile.TemporaryDirectory() as out:
        done = reentrix("scan", project, "--out", out, "--budget", "40", *args)
        report = Path(out, "report.json")
        if not report.exists():
            raise AssertionError(done.stderr)
        return done.returncode, json.loads(report.read_text())


def found(report: dict, tool: str = "reentrix") -> set[tuple[str, str]]:
    return {(f["function"], f["rule"]) for f in report["findings"] if tool in f["tools"]}


def patched_vault(folder: str, patch: Path) -> Path:
    copy = Path(folder, "vault")
    subprocess.run(["cp", "-R", str(VAULT), str(copy)], check=True)
    subprocess.run(["patch", "-p1", "-s", "-i", str(patch)], cwd=copy, check=True)
    return copy


class Report(unittest.TestCase):
    def test_low_findings_of_one_rule_share_a_row(self):
        findings = [Finding("slither", "timestamp", "low", "", "src/A.sol", line, f"A.f{line}") for line in (1, 2)]
        findings += [Finding("wake", "reentrancy", "high", "", "src/A.sol", line, f"A.f{line}") for line in (1, 2)]
        text = markdown({"project": "a", "checks": [], "findings": group(findings), "functions": [], "fuzzed": [], "survivors": []})
        self.assertIn("| timestamp | 2 | A.f1 (src/A.sol:1)<br>A.f2 (src/A.sol:2) |", text)
        self.assertEqual(text.count("| reentrancy | 1 |"), 2)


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
        done = reentrix("verify", *args)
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

    def test_several_proofs_are_judged_apart(self):
        with tempfile.TemporaryDirectory() as folder:
            vault = Path(folder, "vault")
            shutil.copytree(VAULT, vault)
            bugs = vault / "test/bugs"
            bugs.mkdir()
            header = 'pragma solidity ^0.8.20; import { Vault } from "../../src/Vault.sol";'
            owner, wrong = bugs / "Owner.t.sol", bugs / "Wrong.t.sol"
            owner.write_text(header + "contract Stranger { function take(Vault v) public { v.setOwner(address(this)); } }"
                             "contract Owner { function test_taken() public { Vault v = new Vault(); Stranger s = new Stranger();"
                             " s.take(v); require(v.owner() == address(s)); } }")
            wrong.write_text(header + "contract Wrong { function test_wrong() public { require(new Vault().fee() == 9); } }")
            good, stale = VAULT / "fix.patch", Path(folder, "stale.patch")
            stale.write_text(good.read_text().replace("uint256 balance = ", "uint256 other = "))
            code, results = self.verify(vault, owner, wrong, self.proof, "--fix", good, "-", stale)
            _, unfixed = self.verify(vault, owner, self.proof, "--fix", good, "-")
        self.assertEqual(code, 2)
        # The good fix also stops the third proof, which must not count as a broken suite.
        self.assertEqual([(r["file"], r["proof"], r.get("fix")) for r in results], [
            ("test/bugs/Owner.t.sol", "confirmed", "holds"),
            ("test/bugs/Wrong.t.sol", "not confirmed", None),
            ("test/VaultPoC.t.sol", "confirmed", "not judged"),
        ])
        self.assertEqual([r.get("fix") for r in unfixed], ["holds", None])

    def test_invariants_can_be_left_out_and_are_listed(self):
        with tempfile.TemporaryDirectory() as folder:
            vault = Path(folder, "vault")
            shutil.copytree(VAULT, vault)
            with (vault / "foundry.toml").open("a") as config:
                config.write('\nno_match_test = "test_broken"\n')
            header = 'pragma solidity ^0.8.20; import { Vault } from "../src/Vault.sol";'
            # Holds only while anyone can take the vault, so the fix breaks it.
            (vault / "test/Open.t.sol").write_text(header + "contract Open { Vault v; function setUp() public { v = new Vault(); }"
                " function test_broken() public pure { revert(); }"
                " function invariant_open() public { new Taker().take(new Vault()); } }"
                "contract Taker { function take(Vault v) public { v.setOwner(address(this)); } }")
            fix = ("--fix", VAULT / "fix.patch")
            code, result = self.verify(vault, self.proof, *fix)
            self.assertEqual((code, result["fix"]), (1, "rejected"))
            self.assertIn("invariant_open", result["reasons"][0])
            self.assertNotIn("not_run", result)
            code, result = self.verify(vault, self.proof, *fix, "--skip-invariants")
            self.assertEqual((code, result["fix"]), (0, "holds"))
            self.assertEqual(result["not_run"], ["test/Open.t.sol:Open.invariant_open"])
            code, result = self.verify(vault, vault / "test/Open.t.sol", "--skip-invariants")
            self.assertEqual((code, result["proof"]), (1, "not confirmed"))
            self.assertIn("was left out", result["reasons"][0])

    def test_a_wrong_path_or_count_stops_before_compiling(self):
        done = reentrix("verify", VAULT, "Missing.t.sol")
        self.assertEqual(done.returncode, 2)
        self.assertIn("no such file", done.stderr)
        done = reentrix("verify", VAULT, *[self.proof] * 3, "--fix", *[VAULT / "fix.patch"] * 2)
        self.assertEqual(done.returncode, 2)
        self.assertIn("2 fixes for 3 proofs", done.stderr)


class Accounts(unittest.TestCase):
    def test_flags_only_the_functions_open_to_anyone(self):
        _, report = scan(PROJECTS / "accounts", "--only", "accounts")
        functions = ("cancel", "remove", "lockOnBehalf", "setManager")
        self.assertEqual(found(report), {(f"Open.{name}", "unchecked-account") for name in functions})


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


class Invariants(unittest.TestCase):
    def test_reports_each_broken_rule_and_the_calls_that_break_it(self):
        _, report = scan(PROJECTS / "invariants", "--only", "fuzz")
        prefix = "test/Bank.t.sol:BankTest."
        broken = {f["function"]: f["message"] for f in report["findings"] if f["rule"] == "broken-property"}
        self.assertEqual(set(broken), {prefix + "invariant_countIsSmall()", prefix + "invariant_totalIsTheSum()"})
        # The fuzzer can get there through either refund function.
        self.assertRegex(broken[prefix + "invariant_totalIsTheSum()"], r"sum of balances; 1\. deposit\(.*; 2\. refund(Exact)?\(")
        wasted = [f["function"] for f in report["findings"] if f["rule"] == "fuzz-target-reverts"]
        self.assertEqual(wasted, ["test/Bank.t.sol:Handler.refundExact"])
        succeeded = {f["function"].split(".")[-1]: f["succeeded"] for f in report["fuzzed"]}
        self.assertGreater(succeeded["deposit"], succeeded["refundExact"])
        self.assertTrue(report["checks"][0]["note"].startswith("3 properties"))


class LiveChain(unittest.TestCase):
    project = PROJECTS / "live"

    def setUp(self):
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        self.node = subprocess.Popen(["anvil", "--chain-id", "4242", "--port", str(port)], stdout=subprocess.PIPE, text=True)
        self.url = f"http://127.0.0.1:{port}"
        for line in self.node.stdout:
            if "Listening on" in line:
                break

    def tearDown(self):
        self.node.kill()
        self.node.communicate()

    def test_suite_that_only_holds_locally(self):
        _, report = scan(self.project, "--only", "suite", "fork", "--fork-url", self.url, "--fork-block", "0")
        self.assertEqual(found(report, "forge test"), {("test/Chain.t.sol:ChainTest.test_id()", "fails-on-live-chain")})
        self.assertNotIn(self.url, json.dumps(report))

    def test_proof_against_the_live_chain(self):
        proof = self.project / "proof/ChainProof.t.sol"
        self.assertEqual(reentrix("verify", self.project, proof).returncode, 1)
        self.assertEqual(reentrix("verify", self.project, proof, "--fork-url", self.url).returncode, 0)


class Scanners(unittest.TestCase):
    """Each of these needs a tool that is optional, so a machine without it skips the test."""

    def scan_with(self, tool: str, project: Path, check: str) -> dict:
        if not shutil.which(tool):
            self.skipTest(f"{tool} is not installed")
        report = scan(project, "--only", check)[1]
        if report["checks"][0]["status"] == "missing":
            self.skipTest(report["checks"][0]["note"])
        self.assertEqual(report["checks"][0]["status"], "ran", report["checks"][0]["note"])
        return report

    def test_wake(self):
        report = self.scan_with("wake", VAULT, "wake")
        self.assertLessEqual({("Vault.withdraw", "reentrancy"), ("Vault.sweep", "erc20-unchecked-transfer")}, found(report, "wake"))

    def test_semgrep(self):
        report = self.scan_with("semgrep", VAULT, "semgrep")
        self.assertIn(("Vault.setOwner", "open-authority-write"), found(report, "semgrep"))

    def test_workflows(self):
        report = self.scan_with("zizmor", PROJECTS / "quality", "workflows")
        lines = {(f["file"], f["line"]) for f in report["findings"] if f["rule"] == "template-injection"}
        self.assertEqual(lines, {(".github/workflows/deploy.yml", 9)})

    def test_necessist(self):
        with tempfile.TemporaryDirectory() as folder:
            # The planted invariant fails, and Necessist needs a suite that passes.
            copy = Path(folder, "quality")
            shutil.copytree(PROJECTS / "quality", copy)
            contract = copy / "src/Counter.sol"
            contract.write_text(contract.read_text().replace("count = 1000", "count = 14"))
            report = self.scan_with("necessist", copy, "necessist")
        self.assertIn(("GoodTest.test_add_extraStep", "unneeded-test-line"), found(report, "necessist"))


class Hardhat(unittest.TestCase):
    """The vault example, laid out as a Hardhat project."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name, "vault")
        (self.project / "contracts").mkdir(parents=True)
        shutil.copy(VAULT / "src/Vault.sol", self.project / "contracts")
        (self.project / "package.json").write_text("{}")
        (self.project / "node_modules/tool").mkdir(parents=True)
        (self.project / "node_modules/tool/index.js").write_text("")
        (self.project / "hardhat.config.ts").write_text(
            'export default { solidity: { version: "0.8.28", settings: { optimizer: { enabled: true } } } };\n'
        )

    def files(self) -> set[Path]:
        return {path for path in self.project.rglob("*") if ".reentrix" not in path.parts}

    def test_finds_every_planted_bug(self):
        before = self.files()
        code, report = scan(self.project, "--only", "lint", "slither", "access", "suite", "mutation")
        self.assertEqual(code, 0)
        self.assertLessEqual(Vault.expected, {(f["function"], f["rule"]) for f in report["findings"]})
        checks = {c["name"]: c["status"] for c in report["checks"]}
        self.assertEqual((checks["suite"], checks["mutation"]), ("skipped", "skipped"))
        self.assertEqual(self.files(), before)

    def test_proof_and_fix(self):
        proof, fix = self.project.parent / "VaultPoC.t.sol", self.project.parent / "fix.patch"
        proof.write_text((VAULT / "poc/VaultPoC.t.sol").read_text().replace("../src/", "../contracts/"))
        fix.write_text((VAULT / "fix.patch").read_text().replace("/src/", "/contracts/"))
        done = reentrix("verify", self.project, proof, "--fix", fix)
        self.assertEqual(json.loads(done.stdout)["fix"], "holds", done.stdout + done.stderr)

    def test_missing_dependencies_are_an_error(self):
        shutil.rmtree(self.project / "node_modules")
        done = reentrix("scan", self.project)
        self.assertEqual(done.returncode, 2)
        self.assertIn("node_modules is missing", done.stderr)


class Setup(unittest.TestCase):
    def setup_with(self, *flags: str, exit_code: int = 0) -> tuple[subprocess.CompletedProcess, list[str]]:
        """Run setup on a machine whose only installer is a fake uv that writes down its calls."""
        with tempfile.TemporaryDirectory() as folder:
            uv, calls = Path(folder, "uv"), Path(folder, "calls")
            package = '${5%%==*}'
            uv.write_text(f"""#!/bin/sh
echo "$*" >> {calls}
[ {exit_code} = 0 ] || exit {exit_code}
name={package}; name=${{name#eth-}}; name=${{name%-analyzer}}
printf '#!/bin/sh\\n' > {folder}/$name && /bin/chmod +x {folder}/$name
""")
            uv.chmod(0o755)
            done = subprocess.run(
                [sys.executable, "-m", "reentrix.cli", "setup", *flags],
                env={"PATH": folder}, stdin=subprocess.DEVNULL, capture_output=True, text=True,
            )
            return done, calls.read_text().splitlines() if calls.exists() else []

    def test_installs_nothing_without_consent(self):
        done, calls = self.setup_with()
        self.assertEqual(calls, [])
        self.assertIn("slither-analyzer==0.11.3", done.stdout)
        self.assertIn("Nothing was installed", done.stdout)

    def test_installs_pinned_versions_and_lists_the_rest(self):
        done, calls = self.setup_with("--yes")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(len(calls), 4)
        self.assertTrue(all("==" in call for call in calls), calls)
        self.assertIn("brew install gitleaks", done.stdout.split("by hand")[1])

    def test_reports_a_failed_install(self):
        done, _ = self.setup_with("--yes", exit_code=1)
        self.assertEqual(done.returncode, 2)
        self.assertIn("Failed:", done.stdout)


class Release(unittest.TestCase):
    def test_every_manifest_has_the_same_version(self):
        manifests = [json.loads((ROOT / name).read_text())["version"] for name in (".claude-plugin/plugin.json", "gemini-extension.json")]
        self.assertIn(f'version = "{manifests[0]}"', (ROOT / "pyproject.toml").read_text())
        self.assertEqual(manifests[0], manifests[1])


class Safety(unittest.TestCase):
    def test_refuses_a_project_with_ffi(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "foundry.toml").write_text("[profile.default]\nffi = true\n")
            done = reentrix("scan", folder)
        self.assertEqual(done.returncode, 2)
        self.assertIn("ffi", done.stderr)

    def test_project_that_does_not_compile_is_an_error(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "foundry.toml").write_text("[profile.default]\nlibs = []\n")
            Path(folder, "src").mkdir()
            Path(folder, "src/A.sol").write_text("contract A { uint256 x = ; }")
            done = reentrix("scan", folder)
        self.assertEqual(done.returncode, 2)
        self.assertIn("does not compile", done.stderr)


if __name__ == "__main__":
    unittest.main()
