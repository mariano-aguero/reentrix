from dataclasses import dataclass, field

SEVERITIES = ("high", "medium", "low", "info")


@dataclass
class Finding:
    tool: str
    rule: str
    severity: str
    message: str
    file: str = ""
    line: int = 0
    function: str = ""


@dataclass
class CheckRun:
    """Outcome of one check. Only `ran` means the absence of findings says something."""

    name: str
    status: str = "ran"  # ran, failed, missing, timeout, skipped, inconclusive
    note: str = ""
    findings: list[Finding] = field(default_factory=list)
    data: dict = field(default_factory=dict)
    seconds: float = 0.0
