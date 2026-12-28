import json
import os
import signal
import subprocess
from dataclasses import dataclass
from pathlib import Path


class CheckError(Exception):
    """A check could not produce a result. `status` ends up in the report."""

    def __init__(self, status: str, note: str, partial: str = ""):
        super().__init__(note)
        self.partial = partial  # what the tool printed before a timeout
        self.status = status
        self.note = note


@dataclass
class Output:
    code: int
    stdout: str
    stderr: str

    def json(self):
        """Parse stdout, skipping any text a tool prints before the document."""
        starts = [at for at in (self.stdout.find("{"), self.stdout.find("[")) if at >= 0]
        try:
            return json.JSONDecoder().raw_decode(self.stdout[min(starts):])[0]
        except ValueError:
            tail = (self.stderr or self.stdout).strip()[-400:]
            raise CheckError("failed", f"exit {self.code}, no readable output: {tail}") from None


def run(cmd: list[str], cwd: Path, timeout: float, extra_env: dict | None = None) -> Output:
    env = {**os.environ, "NO_COLOR": "1", "FOUNDRY_DISABLE_NIGHTLY_WARNING": "1", **(extra_env or {})}
    try:
        # A new session, so a timeout also stops the processes the tool started.
        proc = subprocess.Popen(
            cmd, cwd=cwd, env=env, text=True, errors="replace", start_new_session=True,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
    except FileNotFoundError:
        raise CheckError("missing", f"{cmd[0]} is not installed") from None
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except BaseException as error:
        os.killpg(proc.pid, signal.SIGKILL)
        partial, _ = proc.communicate()
        if isinstance(error, subprocess.TimeoutExpired):
            raise CheckError("timeout", f"{cmd[0]} stopped after {timeout:.0f} s", partial) from None
        raise
    # Node URLs usually carry an API key, and output ends up in the report.
    secret = (extra_env or {}).get("FOUNDRY_ETH_RPC_URL")
    if secret:
        stdout, stderr = stdout.replace(secret, "<fork url>"), stderr.replace(secret, "<fork url>")
    return Output(proc.returncode, stdout, stderr)
