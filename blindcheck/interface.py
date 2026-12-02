"""Step 16: extract the public interface of a Python project with `ast`.

Only signatures, class names, docstrings and HTTP routes are collected. Function
bodies never leave this module, so the test generator cannot see how the code
works - only what it promises.
"""

from __future__ import annotations

import ast
import hashlib
from pathlib import Path

from .schemas import ClassSig, FunctionSig, PublicInterface, Route

SKIP_DIRS = {
    ".git", ".venv", "venv", "env", "node_modules", "__pycache__", "build", "dist",
    ".tox", ".mypy_cache", ".pytest_cache", "site-packages", ".blindcheck",
}
HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "route", "api_route"}


def is_test_path(rel: Path) -> bool:
    parts = rel.parts
    name = rel.name
    return (
        any(p in {"tests", "test"} for p in parts[:-1])
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
    )


def iter_source_files(root: Path):
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root)
        if any(p in SKIP_DIRS or p.startswith(".") for p in rel.parts[:-1]):
            continue
        if is_test_path(rel) or rel.name == "setup.py":
            continue
        yield path, rel


def module_name(rel: Path) -> str:
    parts = list(rel.with_suffix("").parts)
    if parts and parts[0] == "src":  # src-layout
        parts = parts[1:]
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _signature(args: ast.arguments, returns: ast.expr | None) -> str:
    """Render an argument list without default *values* that could leak logic."""

    def ann(a: ast.arg) -> str:
        return f"{a.arg}: {ast.unparse(a.annotation)}" if a.annotation else a.arg

    out: list[str] = []
    positional = args.posonlyargs + args.args
    defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
    for i, (a, d) in enumerate(zip(positional, defaults, strict=True)):
        piece = ann(a)
        if d is not None:
            piece += f"={_short_default(d)}"
        out.append(piece)
        if args.posonlyargs and i == len(args.posonlyargs) - 1:
            out.append("/")
    if args.vararg:
        out.append("*" + ann(args.vararg))
    elif args.kwonlyargs:
        out.append("*")
    for a, d in zip(args.kwonlyargs, args.kw_defaults, strict=True):
        piece = ann(a)
        if d is not None:
            piece += f"={_short_default(d)}"
        out.append(piece)
    if args.kwarg:
        out.append("**" + ann(args.kwarg))
    sig = f"({', '.join(out)})"
    if returns is not None:
        sig += f" -> {ast.unparse(returns)}"
    return sig


def _short_default(node: ast.expr) -> str:
    if isinstance(node, ast.Constant):
        text = repr(node.value)
        return text if len(text) <= 40 else "..."
    if isinstance(node, (ast.Name, ast.Attribute)):
        return ast.unparse(node)
    return "..."


def _doc(node: ast.AST) -> str | None:
    doc = ast.get_docstring(node)  # type: ignore[arg-type]
    if not doc:
        return None
    return doc.strip()[:500]


def _decorator_names(node) -> list[str]:
    """Decorator names only (`property`, `dataclass(frozen=True)` -> `dataclass`); no arguments' values."""
    names = []
    for dec in node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(target, (ast.Name, ast.Attribute)):
            names.append(ast.unparse(target))
    return names


def _routes_from_decorators(fn: ast.FunctionDef | ast.AsyncFunctionDef, module: str) -> list[Route]:
    routes = []
    for dec in fn.decorator_list:
        if not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute):
            continue
        method = dec.func.attr.lower()
        if method not in HTTP_METHODS or not dec.args:
            continue
        first = dec.args[0]
        if not (isinstance(first, ast.Constant) and isinstance(first.value, str)):
            continue
        methods = [method.upper()]
        if method in {"route", "api_route"}:
            methods = ["GET"]
            for kw in dec.keywords:
                if kw.arg == "methods" and isinstance(kw.value, (ast.List, ast.Tuple)):
                    methods = [
                        e.value.upper() for e in kw.value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)
                    ]
        for m in methods:
            routes.append(Route(module=module, method=m, path=first.value, handler=fn.name))
    return routes


def extract_from_source(source: str, module: str) -> PublicInterface:
    tree = ast.parse(source)
    iface = PublicInterface()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            iface.routes.extend(_routes_from_decorators(node, module))
            if node.name.startswith("_"):
                continue
            iface.functions.append(
                FunctionSig(
                    module=module,
                    qualname=node.name,
                    signature=_signature(node.args, node.returns),
                    docstring=_doc(node),
                    is_async=isinstance(node, ast.AsyncFunctionDef),
                    decorators=[d for d in _decorator_names(node) if d.split(".")[-1] not in HTTP_METHODS],
                )
            )
        elif isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
            methods = []
            fields = []
            for item in node.body:
                if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name) \
                        and not item.target.id.startswith("_"):
                    has_default = " = ..." if item.value is not None else ""
                    fields.append(f"{item.target.id}: {ast.unparse(item.annotation)}{has_default}")
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if item.name.startswith("_") and item.name != "__init__":
                        continue
                    methods.append(
                        FunctionSig(
                            module=module,
                            qualname=f"{node.name}.{item.name}",
                            signature=_signature(item.args, item.returns),
                            docstring=_doc(item),
                            is_async=isinstance(item, ast.AsyncFunctionDef),
                            decorators=_decorator_names(item),
                        )
                    )
            iface.classes.append(
                ClassSig(
                    module=module,
                    name=node.name,
                    bases=[ast.unparse(b) for b in node.bases],
                    methods=methods,
                    docstring=_doc(node),
                    decorators=_decorator_names(node),
                    fields=fields,
                )
            )
    return iface


def extract_interface(root: str | Path) -> PublicInterface:
    root = Path(root)
    combined = PublicInterface()
    for path, rel in iter_source_files(root):
        try:
            source = path.read_text(encoding="utf-8")
            part = extract_from_source(source, module_name(rel))
        except (SyntaxError, UnicodeDecodeError, ValueError):
            continue
        combined.functions.extend(part.functions)
        combined.classes.extend(part.classes)
        combined.routes.extend(part.routes)
    return combined


def interface_hash(iface: PublicInterface) -> str:
    """Tests are reused across PR updates while this hash is unchanged (Step 27)."""
    return hashlib.sha256(iface.render().encode()).hexdigest()[:16]


def importable_names(iface: PublicInterface) -> dict[str, str]:
    """Map top-level public name -> module it lives in."""
    names: dict[str, str] = {}
    for f in iface.functions:
        names.setdefault(f.qualname, f.module)
    for c in iface.classes:
        names.setdefault(c.name, c.module)
    return names
