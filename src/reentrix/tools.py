import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .shell import run


@dataclass
class Tool:
    name: str
    purpose: str
    install: str
    slow: bool = False  # compiled from source, so left out unless asked for


# Python 3.12, because not every tool here has packages for the newest one.
UV = "uv tool install --python 3.12"
FORGE = "https://getfoundry.sh (1.10 or later)"
OPTIONAL = [
    Tool("slither", "slither", f"{UV} slither-analyzer==0.11.3"),
    Tool("wake", "wake", f"{UV} eth-wake==5.0.0"),
    Tool("semgrep", "semgrep, with `reentrix rules`", f"{UV} semgrep==1.190.0"),
    Tool("zizmor", "workflows", f"{UV} zizmor==1.33.1"),
    Tool("gitleaks", "secrets", "brew install gitleaks"),
    Tool("osv-scanner", "dependencies", "brew install osv-scanner"),
    Tool("medusa", "medusa, only with a medusa.json", "brew install medusa"),
    Tool("z3", "symbolic", "brew install z3"),
    Tool("necessist", "necessist", "cargo install necessist --version 3.3.1 --locked", slow=True),
]


def doctor() -> int:
    for tool in [Tool("forge", "required", FORGE), *OPTIONAL]:
        found = shutil.which(tool.name)
        print(f"{'ok     ' if found else 'missing'} {tool.name:12} {tool.purpose}{'' if found else f': {tool.install}'}")
    if not shutil.which("forge"):
        return 2
    help_text = run(["forge", "test", "--help"], Path.cwd(), 60).stdout
    lacking = [flag for flag in ("--mutate", "--symbolic", "--brutalize") if flag not in help_text]
    if lacking:
        print(f"old     forge lacks {', '.join(lacking)}: run foundryup")
    return 2 if lacking else 0


def show(title: str, lines: list[str]) -> None:
    if lines:
        print(f"{title}:", *(f"  {line}" for line in lines), sep="\n", flush=True)


def setup(everything: bool, yes: bool) -> int:
    missing = [tool for tool in OPTIONAL if not shutil.which(tool.name)]
    wanted = [tool for tool in missing if everything or not tool.slow]
    ready = [tool for tool in wanted if shutil.which(tool.install.split()[0])]

    show("Will run", [tool.install for tool in ready])
    show("Install by hand, its installer is not on this machine", [t.install for t in wanted if t not in ready])
    show("Left out because it compiles for minutes, add --all to include it", [t.install for t in missing if t not in wanted])
    if not shutil.which("forge"):
        show("Required, install by hand", [FORGE])
    if not ready:
        print("Nothing to install.")
        return 0
    if not yes and not confirmed():
        print("Nothing was installed.")
        return 0

    failed = [tool.install for tool in ready if subprocess.run(tool.install.split()).returncode != 0]
    hidden = [t.name for t in ready if t.install not in failed and not shutil.which(t.name)]
    print()
    doctor()
    show("Failed", failed)
    show("Installed, but in a folder that is not in PATH (for uv, run `uv tool update-shell`)", hidden)
    return 2 if failed or hidden else 0


def confirmed() -> bool:
    if not sys.stdin.isatty():
        print("Add --yes to install.")
        return False
    return input("Install? [y/N] ").strip().lower() in ("y", "yes")
