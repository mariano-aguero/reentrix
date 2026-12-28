"""Lets forge compile a Hardhat project. Everything here changes the temporary copy only."""

import json
import re
from pathlib import Path

from .shell import CheckError


def config_file(root: Path) -> Path | None:
    """The Hardhat config, unless the project also has one for Foundry, which then decides."""
    if (root / "foundry.toml").exists():
        return None
    return next(iter(sorted(root.glob("hardhat.config.*"))), None)


def prepare(copy: Path, config: Path) -> None:
    if (copy / "package.json").exists() and not (copy / "node_modules").is_dir():
        raise CheckError("failed", "node_modules is missing: install the dependencies of the project first")
    # The config is a program. It is read as text, because running it would run the project's code.
    text = re.sub(r"^\s*//.*$", "", config.read_text(), flags=re.M)
    sources = re.search(r"""\bsources\s*:\s*["'`]([^"'`$]+)["'`]""", text)
    folder = sources[1].removeprefix("./").rstrip("/") if sources else "contracts"
    optimizer = bool(re.search(r"enabled\s*:\s*true", text))
    via_ir = bool(re.search(r"viaIR\s*:\s*true", text))
    versions = set(re.findall(r"""["'`](0\.[4-8]\.\d+)["'`]""", text))
    # With several versions, forge picks one per file from its pragma, as Hardhat does.
    pinned = [f'solc = "{versions.pop()}"'] if len(versions) == 1 else []
    (copy / "foundry.toml").write_text("\n".join([
        "[profile.default]",
        f"src = {json.dumps(folder)}",
        'libs = ["node_modules"]',
        'out = "out_forge"',
        'cache_path = "cache_forge"',
        f"optimizer = {json.dumps(optimizer)}",
        f"via_ir = {json.dumps(via_ir)}",
        *pinned,
        "",
    ]))
    # Every check copies the project, and most of node_modules is JavaScript.
    for path in (copy / "node_modules").rglob("*"):
        if path.suffix not in (".sol", ".json") and (path.is_symlink() or path.is_file()) and not path.is_dir():
            path.unlink()
