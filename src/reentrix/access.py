"""Finds functions that change who is in charge, or a protected setting, without checking the caller.

Works on the compiler's AST and follows internal calls, modifiers and overrides.
"""

from dataclasses import dataclass, field

from .model import CheckRun, Finding
from .project import Project, Unit, walk

SENDER_HELPERS = {"_msgSender", "msgSender"}
ORDERING = {"<", "<=", ">", ">="}
INIT_MODIFIERS = {"initializer", "reinitializer", "onlyInitializing"}


@dataclass
class Facts:
    """What a function does with the caller, its internal calls included."""

    checks: bool = False  # any condition or trusted call that involves the caller
    privileged: bool = False  # only a role can pass, not the owner of one record or balance
    trusted: set[int] = field(default_factory=set)  # variables that decide who is authorized
    writes: set[int] = field(default_factory=set)  # variables written at a key other than the caller
    tested: set[int] = field(default_factory=set)  # variables read in any condition
    initializer: bool = False

    def merge(self, other: "Facts") -> None:
        self.checks |= other.checks
        self.privileged |= other.privileged
        self.initializer |= other.initializer
        self.trusted |= other.trusted
        self.writes |= other.writes
        self.tested |= other.tested


class Analyzer:
    def __init__(self, unit: Unit, contract: dict):
        self.unit = unit
        # Most derived first, so the first match is the one that runs.
        self.members = [
            node
            for base in contract["linearizedBaseContracts"]
            for node in unit.nodes.get(base, {}).get("nodes", [])
            if node["nodeType"] in ("FunctionDefinition", "ModifierDefinition")
        ]
        self.active: set[tuple] = set()

    def entries(self):
        seen = set()
        for node in self.members:
            if node["nodeType"] != "FunctionDefinition" or not node.get("implemented"):
                continue
            if node["kind"] == "constructor" or node["visibility"] not in ("public", "external"):
                continue
            if node["stateMutability"] in ("view", "pure") or signature(node) in seen:
                continue
            seen.add(signature(node))
            yield node

    def facts(self, definition: dict, caller: frozenset = frozenset()) -> Facts:
        """`caller` holds the ids of the parameters that carry the caller's address."""
        facts = Facts()
        key = (definition["id"], caller)
        if key in self.active or not definition.get("body"):
            return facts
        self.active.add(key)
        scope = set(caller) | {
            declaration["id"]
            for node in walk(definition["body"])
            if node["nodeType"] == "VariableDeclarationStatement" and self.is_caller(node.get("initialValue"), caller)
            for declaration in node["declarations"] if declaration
        }
        for invocation in definition.get("modifiers", []):
            target = self.resolve(invocation["modifierName"])
            if target and target["nodeType"] == "ModifierDefinition":
                facts.initializer |= target["name"] in INIT_MODIFIERS
                facts.merge(self.facts(target, self.bind(target, invocation.get("arguments") or [], scope)))
        for node in walk(definition["body"]):
            self.visit(node, scope, facts)
        self.active.remove(key)
        return facts

    def visit(self, node: dict, scope: set, facts: Facts) -> None:
        kind = node["nodeType"]
        if kind == "IfStatement":
            self.condition(node["condition"], scope, facts)
        elif kind == "Assignment":
            self.write(node["leftHandSide"], scope, facts)
        elif kind == "UnaryOperation" and node["operator"] in ("++", "--", "delete"):
            self.write(node["subExpression"], scope, facts)
        elif kind == "YulFunctionCall" and node["functionName"]["name"] == "caller":
            facts.checks = facts.privileged = True
        elif kind == "FunctionCall":
            self.call(node, scope, facts)

    def call(self, node: dict, scope: set, facts: Facts) -> None:
        callee = node["expression"]
        name = callee.get("name") or callee.get("memberName")
        if name in ("require", "assert") and callee["nodeType"] == "Identifier":
            self.condition(node["arguments"][0], scope, facts)
            return
        if name == "ecrecover":
            facts.checks = True
        if name in ("push", "pop") and callee["nodeType"] == "MemberAccess":
            self.write(callee["expression"], scope, facts)
        target = self.resolve(callee)
        if target and target["nodeType"] == "FunctionDefinition" and target.get("implemented") and not is_external(callee):
            facts.merge(self.facts(target, self.bind(target, node["arguments"], scope)))
        elif delegates_check(callee):
            if any(self.is_caller(arg, scope) for arg in node["arguments"]):
                facts.checks = facts.privileged = True

    def condition(self, node: dict, scope: set, facts: Facts) -> None:
        facts.tested |= self.reads(node)
        if not self.is_caller(node, scope):
            return
        facts.checks = True
        for part in split(node):
            if part.get("operator") in ORDERING or not self.is_caller(part, scope):
                continue
            variables = self.reads(part)
            facts.trusted |= variables
            compares = part.get("operator") in ("==", "!=")
            facts.privileged |= any(self.names_role(v, compares) for v in variables)

    def names_role(self, variable: int, compares: bool) -> bool:
        declaration = self.unit.nodes[variable]
        kind = declaration["typeDescriptions"]["typeString"]
        if kind.startswith("mapping"):
            # `ownerOf[id] == msg.sender` is about one record, and `approved[user][msg.sender]` about one user.
            return not compares and not kind.startswith("mapping(address => mapping(address")
        return decides_access(declaration)

    def write(self, target: dict, scope: set, facts: Facts) -> None:
        if target["nodeType"] == "TupleExpression":
            for part in filter(None, target["components"]):
                self.write(part, scope, facts)
            return
        variable = self.variable(target)
        keys = [n["indexExpression"] for n in walk(target) if n["nodeType"] == "IndexAccess"]
        if variable and not any(self.is_caller(key, scope) for key in keys):
            facts.writes.add(variable)

    def variable(self, node: dict) -> int | None:
        """Id of the state variable, or of the field when the struct comes from a storage getter."""
        member = None
        while node["nodeType"] in ("IndexAccess", "MemberAccess"):
            if node["nodeType"] == "MemberAccess":
                field_id = node.get("referencedDeclaration")
                is_field = self.unit.nodes.get(field_id, {}).get("nodeType") == "VariableDeclaration"
                member = field_id if is_field else None
            node = node.get("baseExpression") or node["expression"]
        if node["nodeType"] == "FunctionCall":
            return member
        declaration = self.unit.nodes.get(node.get("referencedDeclaration"), {})
        if declaration.get("stateVariable"):
            return declaration["id"]
        if declaration.get("storageLocation") == "storage" and declaration["id"] in self.unit.getter_locals:
            return member
        return None

    def reads(self, node: dict, depth: int = 4) -> set[int]:
        found = set()
        for part in walk(node):
            if part["nodeType"] in ("Identifier", "MemberAccess", "IndexAccess"):
                variable = self.variable(part)
                if variable:
                    found.add(variable)
            target = self.internal_target(part)
            if target and depth:
                found |= self.reads(target["body"], depth - 1)
        return found

    def is_caller(self, node: dict | None, scope, depth: int = 4) -> bool:
        """The expression depends on who calls."""
        for part in walk(node):
            if part["nodeType"] == "MemberAccess" and part["memberName"] == "sender":
                if part["expression"].get("name") == "msg":
                    return True
            if part["nodeType"] == "Identifier":
                if part["name"] in SENDER_HELPERS or part.get("referencedDeclaration") in scope:
                    return True
            target = self.internal_target(part)
            if target and depth and self.is_caller(target["body"], (), depth - 1):
                return True
        return False

    def internal_target(self, node: dict) -> dict | None:
        if node["nodeType"] != "FunctionCall" or is_external(node["expression"]):
            return None
        target = self.resolve(node["expression"])
        if target and target["nodeType"] == "FunctionDefinition" and target.get("body"):
            return target
        return None

    def resolve(self, reference: dict) -> dict | None:
        found = self.unit.nodes.get(reference.get("referencedDeclaration"))
        if not found or found["nodeType"] not in ("FunctionDefinition", "ModifierDefinition"):
            return None
        before = reference.get("expression", {})
        # `super.f()` and `Base.f()` run that version, not the most derived one.
        names_base = self.unit.nodes.get(before.get("referencedDeclaration"), {}).get("nodeType") == "ContractDefinition"
        if before.get("name") == "super" or names_base or found not in self.members:
            return found
        return next(node for node in self.members if signature(node) == signature(found))

    def bind(self, target: dict, arguments: list, scope) -> frozenset:
        parameters = target["parameters"]["parameters"]
        # Library calls written as `x.f(y)` pass `x` first and leave it out of the arguments.
        offset = max(len(parameters) - len(arguments), 0)
        return frozenset(
            parameter["id"]
            for parameter, argument in zip(parameters[offset:], arguments)
            if self.is_caller(argument, scope)
        )


def split(node: dict) -> list[dict]:
    if node.get("operator") in ("&&", "||"):
        return split(node["leftExpression"]) + split(node["rightExpression"])
    if node["nodeType"] == "TupleExpression" and len(node["components"]) == 1:
        return split(node["components"][0])
    if node.get("operator") == "!":
        return split(node["subExpression"])
    return [node]


def signature(node: dict) -> tuple:
    types = tuple(p["typeDescriptions"]["typeString"] for p in node["parameters"]["parameters"])
    return node["nodeType"], node["name"] or node.get("kind"), types


def is_external(callee: dict) -> bool:
    return " external" in callee.get("typeDescriptions", {}).get("typeString", "")


def delegates_check(callee: dict) -> bool:
    """`acl.requireAdmin(msg.sender)` or `acl.canCall(msg.sender)`, but not `token.balanceOf(msg.sender)`."""
    kind = callee.get("typeDescriptions", {}).get("typeString", "")
    # Some interfaces leave out `view`: `acl.checkRole(ROLE, msg.sender)`.
    if is_external(callee) and callee.get("memberName", "").startswith(("check", "require", "only")):
        return True
    return is_external(callee) and " view" in kind and ("returns" not in kind or kind.endswith("returns (bool)"))


def decides_access(declaration: dict) -> bool:
    """An address, or a set of addresses. Records such as `ownerOf[id]` are created by anyone."""
    kind = declaration["typeDescriptions"]["typeString"]
    is_flag_per_address = kind.startswith("mapping(address") and kind.endswith("=> bool)")
    return kind.startswith(("address", "contract ")) or is_flag_per_address


def access(project: Project, _budget: float) -> CheckRun:
    findings: dict[tuple, Finding] = {}
    unchecked = set()
    for unit, _, contract in project.contracts():
        if contract["contractKind"] != "contract" or contract["abstract"]:
            continue
        analyzer = Analyzer(unit, contract)
        entries = [(node, analyzer.facts(node)) for node in analyzer.entries()]
        trusted = {v for _, facts in entries for v in facts.trusted if decides_access(unit.nodes[v])}
        guarded = {v for _, facts in entries if facts.privileged for v in facts.writes}
        for node, facts in entries:
            if facts.checks:
                continue
            file = next(f for f, ast in unit.sources.items() if ast["src"].split(":")[2] == node["src"].split(":")[2])
            line = project.lines(file, node)[0] if project.is_source(file) else 0
            unchecked.add(project.function_at(file, line))
            for variable in facts.writes & (trusted | guarded):
                rule, severity, message = verdict(unit.nodes[variable], variable in trusted, variable in facts.tested, facts)
                key = (file, node["src"], unit.nodes[variable]["name"])
                where = project.function_at(file, line) or f"{contract['name']}.{node['name'] or node['kind']}"
                findings[key] = Finding("reentrix", rule, severity, message, file, line, where)
    return CheckRun("access", findings=list(findings.values()), data={"unchecked": sorted(unchecked - {""})})


def verdict(variable: dict, is_trusted: bool, is_one_shot: bool, facts: Facts) -> tuple[str, str, str]:
    name = variable["name"]
    if facts.initializer or (is_trusted and is_one_shot):
        return "open-initializer", "info", (
            f"sets `{name}` once for whoever calls first; deploy and initialize in one transaction"
        )
    if is_trusted:
        return "open-authority-write", "high", f"anyone can change `{name}`, which decides who is authorized"
    return "inconsistent-guard", "medium", f"writes `{name}` with no caller check; another function checks the caller first"
