import json
import shutil
import subprocess
import sys
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from . import hardhat
from .shell import CheckError, run


# Forge compiles again when these differ between two commands. Dynamic linking rewrites
# test files before compiling, which shifts every position in the AST.
BUILD = ["--build-info", "--ast", "--no-dynamic-test-linking"]


def walk(node):
    """Yield every AST node under `node`, itself included."""
    stack = [node]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            if "nodeType" in item:
                yield item
            stack.extend(reversed(item.values()))
        elif isinstance(item, list):
            stack.extend(reversed(item))


@dataclass
class Function:
    contract: str
    name: str
    file: str
    start: int
    end: int
    visibility: str
    mutability: str

    @property
    def label(self) -> str:
        return f"{self.contract}.{self.name}"

    @property
    def is_entry(self) -> bool:
        """Anyone can send a transaction to it and it can change state."""
        writes = self.mutability not in ("view", "pure")
        return self.visibility in ("public", "external") and writes and self.name != "constructor"


@dataclass
class Unit:
    """One compiler run. Node ids are only unique inside it."""

    sources: dict[str, dict]
    nodes: dict[int, dict] = field(default_factory=dict)

    def __post_init__(self):
        for ast in self.sources.values():
            for node in walk(ast):
                if "id" in node:
                    self.nodes[node["id"]] = node

    @cached_property
    def getter_locals(self) -> set[int]:
        """Locals set from a call, as in `Layout storage $ = _layout();`."""
        return {
            declared
            for node in self.nodes.values()
            if node["nodeType"] == "VariableDeclarationStatement"
            and (node.get("initialValue") or {}).get("nodeType") == "FunctionCall"
            for declared in node["assignments"]
        }


class Project:
    def __init__(self, root: Path, work: Path, timeout: float, proofs: list[Path] = []):
        self.root = root
        self.work = work
        self.base = self.copy("base", root)
        self.hardhat = hardhat.config_file(root)
        if self.hardhat:
            hardhat.prepare(self.base, self.hardhat)
        self.config = run(["forge", "config", "--json"], self.base, 60).json()
        self.src = self.config["src"].rstrip("/") + "/"
        self.test = self.config["test"].rstrip("/") + "/"
        self.proofs = [self._place(proof.resolve()) for proof in proofs]
        self.focus: list[str] = []  # files to mutate; empty means all
        self.fork: dict[str, str] = {}  # settings that point forge at a live chain
        self.units: list[Unit] = []
        self.functions: list[Function] = []
        self.test_functions: list[Function] = []
        self._lines: dict[str, list[int]] = {}
        # History can outweigh the code many times, and every check copies this folder.
        shutil.rmtree(self.base / ".git", ignore_errors=True)
        self._build(timeout)

    def copy(self, name: str, source: Path | None = None) -> Path:
        """Clone the project. Each check gets its own copy: they share build folders otherwise."""
        target = self.work / name
        clone = ["-Rc"] if sys.platform == "darwin" else ["-R", "--reflink=auto"]
        subprocess.run(["cp", *clone, str(source or self.base), str(target)], check=True)
        return target

    def _place(self, proof: Path) -> str:
        """Put a proof in the test folder of the copy, or leave it where it already is in there."""
        tests = self.root / self.test
        inside = proof.is_relative_to(tests)
        target = (Path(self.test) / (proof.relative_to(tests) if inside else proof.name)).as_posix()
        if not inside:
            if (self.base / target).exists():
                raise CheckError("failed", f"{target} already exists in the project; rename the proof")
            (self.base / target).parent.mkdir(exist_ok=True)
            shutil.copy(proof, self.base / target)
        return target

    def _build(self, timeout: float) -> None:
        for folder in (self.config["out"], self.config["cache_path"]):
            shutil.rmtree(self.base / folder, ignore_errors=True)
        built = run(["forge", "build", *BUILD], self.base, timeout)
        if built.code != 0:
            raise CheckError("failed", f"the project does not compile:\n{built.stderr[-2000:]}")
        for path in sorted((self.base / self.config["out"] / "build-info").glob("*.json")):
            output = json.loads(path.read_text()).get("output", {})
            sources = {name: s["ast"] for name, s in output.get("sources", {}).items() if s.get("ast")}
            self.units.append(Unit({self.relative(name): ast for name, ast in sources.items()}))
        if not any(self.contracts()):
            raise CheckError("failed", f"no contracts found under {self.src}")
        self.functions = self._index()
        self.test_functions = self._index(tests=True)

    def _index(self, tests: bool = False) -> list[Function]:
        seen, functions = set(), []
        for _, file, contract in self.contracts(tests):
            for node in contract["nodes"]:
                key = (file, node["src"])
                if node["nodeType"] != "FunctionDefinition" or not node.get("implemented") or key in seen:
                    continue
                seen.add(key)
                start, end = self.lines(file, node)
                functions.append(Function(
                    contract["name"], node["name"] or node["kind"], file, start, end,
                    node["visibility"], node["stateMutability"],
                ))
        repeated = Counter((f.file, f.label) for f in functions)
        for function in functions:
            if repeated[function.file, function.label] > 1:
                function.name += f"@{function.start}"
        return functions

    @property
    def only_js_tests(self) -> bool:
        return bool(self.hardhat) and not any(f.file.endswith(".t.sol") for f in self.test_functions)

    def is_test(self, file: str) -> bool:
        """Some projects keep their tests and mocks inside the source folder."""
        *folders, name = Path(file).parts
        inside = name.startswith("Mock") or any(f in ("test", "tests") or "mock" in f.lower() for f in folders)
        return (file.startswith(self.src) and inside) or file.startswith(self.test) or file.endswith((".t.sol", ".s.sol"))

    def is_source(self, file: str) -> bool:
        return file.startswith(self.src) and not self.is_test(file)

    def contracts(self, tests: bool = False):
        """Yield (unit, file, contract node) for the project's own contracts, or for its tests."""
        for unit in self.units:
            for file, ast in unit.sources.items():
                if not (self.is_test(file) if tests else self.is_source(file)):
                    continue
                for node in ast["nodes"]:
                    if node["nodeType"] == "ContractDefinition":
                        yield unit, file, node

    def lines(self, file: str, node: dict) -> tuple[int, int]:
        if file not in self._lines:
            data = (self.base / file).read_bytes()
            self._lines[file] = [0] + [at + 1 for at, byte in enumerate(data) if byte == 10]
        start, length = map(int, node["src"].split(":")[:2])
        breaks = self._lines[file]
        return bisect_right(breaks, start), bisect_right(breaks, start + max(length, 1) - 1)

    def text(self, file: str, node: dict) -> str:
        start, length = map(int, node["src"].split(":")[:2])
        return (self.base / file).read_bytes()[start:start + length].decode(errors="replace")

    def function_at(self, file: str, line: int) -> str:
        for function in self.functions + self.test_functions:
            if function.file == file and function.start <= line <= function.end:
                return function.label
        return ""

    def relative(self, path: str) -> str:
        """Path inside the project, whichever copy a tool ran in."""
        full = Path(path)
        if not full.is_absolute():
            return full.as_posix().removeprefix("./")
        for parent in (self.root, self.work):
            if full.is_relative_to(parent):
                inner = full.relative_to(parent)
                return Path(*inner.parts[parent == self.work:]).as_posix()
        return path
