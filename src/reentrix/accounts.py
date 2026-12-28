"""Finds functions where the caller picks whose record to change and nothing checks that it is theirs.

An addition is left out: paying into the account of another user is normal.
"""

from .access import INIT_MODIFIERS, ORDERING, Analyzer, delegates_check, split
from .model import CheckRun, Finding
from .project import Project, Unit, walk

CALLER, INPUT = "caller", "input"


class Tracer:
    """Follows the inputs of one entry point to the storage it writes, through internal calls."""

    def __init__(self, analyzer: Analyzer):
        self.analyzer = analyzer
        self.nodes = analyzer.unit.nodes
        self.active: set[int] = set()
        self.written: set[int] = set()  # mappings where the caller chose the entry
        self.empty: set[int] = set()  # mappings whose entry has to be empty, so it is nobody's yet
        self.guarded = False  # some callers are turned away

    def follow(self, definition: dict, known: dict) -> None:
        """`known` maps a variable id to where its value comes from, or to the storage it points at."""
        if definition["id"] in self.active or not definition.get("body"):
            return
        self.active.add(definition["id"])
        known = dict(known)
        for invocation in definition.get("modifiers", []):
            target = self.analyzer.resolve(invocation["modifierName"])
            if target and target["nodeType"] == "ModifierDefinition":
                self.guarded |= target["name"] in INIT_MODIFIERS
                self.follow(target, self.bind(target, invocation, known))
        for node in walk(definition["body"]):
            self.visit(node, known)
        self.active.remove(definition["id"])

    def visit(self, node: dict, known: dict) -> None:
        kind = node["nodeType"]
        if kind == "VariableDeclarationStatement" and node.get("initialValue"):
            for declaration in filter(None, node["declarations"]):
                known[declaration["id"]] = self.value(node["initialValue"], declaration, known)
        elif kind == "Assignment":
            target = node["leftHandSide"].get("referencedDeclaration")
            value = self.origin(node["rightHandSide"], known)
            # After `who = msg.sender; if (other != 0) who = other;` the caller can still choose.
            if known.get(target) == CALLER and value == INPUT:
                known[target] = INPUT
            # A record that stores the caller is the caller's own.
            if node["operator"] != "+=" and value != CALLER:
                self.write(node["leftHandSide"], known)
            if node["operator"] == "-=":
                # The caller pays from an entry of their own.
                self.guarded |= CALLER in (self.place(node["leftHandSide"], known) or (0, ()))[1]
        elif kind == "UnaryOperation" and node["operator"] in ("--", "delete"):
            self.write(node["subExpression"], known)
        elif kind == "IfStatement" and (leaves(node["trueBody"]) or leaves(node.get("falseBody"))):
            self.condition(node["condition"], known, leaves(node["trueBody"]))
        elif kind == "IndexAccess":
            # `allowance[owner][msg.sender]` is a permission the owner gave.
            keys = (self.place(node, known) or (0, ()))[1]
            self.guarded |= CALLER in keys and INPUT in keys
        elif kind == "YulFunctionCall" and node["functionName"]["name"] == "caller":
            self.guarded = True
        elif kind == "FunctionCall":
            self.call(node, known)

    def call(self, node: dict, known: dict) -> None:
        callee = node["expression"]
        target = self.analyzer.internal_target(node)
        if callee.get("name") in ("require", "assert"):
            self.condition(node["arguments"][0], known, False)
        elif callee.get("name") == "ecrecover":
            self.guarded = True
        elif target:
            self.follow(target, self.bind(target, node, known))
        elif delegates_check(callee):
            self.guarded |= any(self.origin(argument, known) == CALLER for argument in node["arguments"])

    def condition(self, node: dict, known: dict, rejects: bool) -> None:
        """`rejects` is true for `if (condition) revert`, false for `require(condition)`."""
        for part in split(node):
            if part.get("operator") not in ORDERING and self.origin(part, known) == CALLER:
                self.guarded = True
            if part.get("operator") == ("!=" if rejects else "=="):
                sides = part["leftExpression"], part["rightExpression"]
                if any(is_zero(side) for side in sides):
                    for side in sides:
                        self.must_be_empty(side, known)
        flag = node if rejects else node.get("subExpression", {}) if node.get("operator") == "!" else {}
        if flag.get("typeDescriptions", {}).get("typeString") == "bool":
            self.must_be_empty(flag, known)

    def must_be_empty(self, node: dict, known: dict) -> None:
        # In a record only an address says whether it exists: `closed == false` does not.
        is_address = node["typeDescriptions"]["typeString"].startswith(("address", "contract"))
        place = self.place(node, known) if node["nodeType"] == "IndexAccess" or is_address else None
        if place:
            self.empty.add(place[0])

    def bind(self, target: dict, call: dict, known: dict) -> dict:
        parameters = target["parameters"]["parameters"]
        arguments = call.get("arguments") or []
        # `x.f(y)` passes `x` first and leaves it out of the arguments.
        if len(arguments) < len(parameters) and call.get("expression", {}).get("nodeType") == "MemberAccess":
            arguments = [call["expression"]["expression"], *arguments]
        return {p["id"]: self.value(a, p, known) for p, a in zip(parameters, arguments)}

    def value(self, node: dict, declaration: dict, known: dict):
        if declaration.get("storageLocation") == "storage":
            return self.place(node, known)
        return self.origin(node, known)

    def origin(self, node: dict, known: dict) -> str | None:
        if self.analyzer.is_caller(node, ()):
            return CALLER
        found = {known.get(p.get("referencedDeclaration")) for p in walk(node) if p["nodeType"] == "Identifier"}
        return CALLER if CALLER in found else INPUT if INPUT in found else None

    def place(self, node: dict, known: dict) -> tuple | None:
        """The state variable behind an expression and the origin of each key used to reach it."""
        keys = []
        while node["nodeType"] in ("IndexAccess", "MemberAccess"):
            if node["nodeType"] == "IndexAccess":
                if node["baseExpression"]["typeDescriptions"]["typeString"].startswith("mapping"):
                    keys.append(self.origin(node["indexExpression"], known))
                node = node["baseExpression"]
            else:
                node = node["expression"]
        if node["nodeType"] != "Identifier":
            return None
        before = known.get(node.get("referencedDeclaration"))
        if isinstance(before, tuple):
            return before[0], (*before[1], *keys)
        declaration = self.nodes.get(node.get("referencedDeclaration"), {})
        return (declaration["id"], tuple(keys)) if declaration.get("stateVariable") else None

    def write(self, target: dict, known: dict) -> None:
        if target["nodeType"] == "TupleExpression":
            for part in filter(None, target["components"]):
                self.write(part, known)
            return
        place = self.place(target, known)
        if place and place[1] and set(place[1]) == {INPUT}:
            self.written.add(place[0])


def leaves(body: dict | None) -> bool:
    """The branch ends the call, by itself and not under another condition."""
    if not body:
        return False
    statements = body["statements"] if body["nodeType"] == "Block" else [body]
    return any(
        s["nodeType"] in ("RevertStatement", "Return")
        or s["nodeType"] == "ExpressionStatement" and s["expression"].get("expression", {}).get("name") == "revert"
        for s in statements
    )


def is_zero(node: dict) -> bool:
    if node["nodeType"] == "FunctionCall" and node["kind"] == "typeConversion":
        return is_zero(node["arguments"][0])
    return node["nodeType"] == "Literal" and node.get("value") in ("0", "false")


def belongs_to_someone(unit: Unit, variable: dict) -> bool:
    """A mapping from an address, or to a record that stores one."""
    kind = variable["typeName"]
    while kind["nodeType"] == "Mapping":
        if kind["keyType"].get("name") == "address":
            return True
        kind = kind["valueType"]
    fields = unit.nodes.get(kind.get("referencedDeclaration"), {}).get("members", [])
    return any(f["typeDescriptions"]["typeString"].startswith("address") for f in fields)


def accounts(project: Project, _budget: float) -> CheckRun:
    findings: dict[tuple, Finding] = {}
    for unit, _, contract in project.contracts():
        if contract["contractKind"] != "contract" or contract["abstract"]:
            continue
        analyzer = Analyzer(unit, contract)
        for node in analyzer.entries():
            if any("sig" in p["name"].lower() for p in node["parameters"]["parameters"]):
                continue  # the owner signs and anyone can send it
            tracer = Tracer(analyzer)
            tracer.follow(node, {p["id"]: INPUT for p in node["parameters"]["parameters"]})
            if tracer.guarded:
                continue
            changed = tracer.written - tracer.empty
            names = sorted(unit.nodes[v]["name"] for v in changed if belongs_to_someone(unit, unit.nodes[v]))
            file = next(f for f, ast in unit.sources.items() if ast["src"].split(":")[2] == node["src"].split(":")[2])
            if names and project.is_source(file):
                line = project.lines(file, node)[0]
                listed = ", ".join(f"`{name}`" for name in names)
                message = f"anyone can change an entry of {listed} that belongs to someone else"
                findings[file, line] = Finding(
                    "reentrix", "unchecked-account", "medium", message, file, line, project.function_at(file, line),
                )
    return CheckRun("accounts", findings=list(findings.values()))
