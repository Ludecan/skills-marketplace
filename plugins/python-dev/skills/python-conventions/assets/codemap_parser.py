"""The Python parser of the code map: symbols, signatures, docstrings and hashes from the stdlib `ast`.

The `engineering-core:codemap` engine loads this file. Its interface is in the code map contract
(`references/code-map-contract.md` in `engineering-core:project-instructions`).

Test modules (`test_*.py`, `conftest.py`) and `setup.py` need no doc comment. Names that start with `_` are
private, except `__init__` and `__call__`. `check` asks for no doc comment on other dunder methods.

The hash says what a doc comment described (`check --since` compares it between two versions):
  function or method  its code, without the docstring
  class               its bases and the signatures of its members
  module              the signatures of its top-level definitions
"""
import ast, copy, hashlib, warnings

NAME = "python"
EXTENSIONS = (".py",)
SKIP_DIRS = {"__pycache__", "venv", "site-packages"}
SKIP_DIR_SUFFIXES = (".egg-info",)
FOLDER_FILE = "__init__.py"   # its docstring is the folder's description
DOC_NAME = "docstring"        # what `check` calls a doc comment


def skip_file(name):
    """Test and packaging modules need no doc comments."""
    return name.startswith("test_") or name in ("conftest.py", "setup.py")


def _h(text):
    return hashlib.sha1(text.encode()).hexdigest()[:10]


def _short(s, n=24):
    return s if len(s) <= n else s[: n - 1] + "…"


def _arg(a, default=None):
    out = a.arg + (": " + _short(ast.unparse(a.annotation), 30) if a.annotation else "")
    return out + ("=" + _short(ast.unparse(default)) if default is not None else "")


def signature(node, drop_first=False):
    """`name(args) -> ret` of a function, with long annotations and defaults cut."""
    a = node.args
    pos = a.posonlyargs + a.args
    defaults = [None] * (len(pos) - len(a.defaults)) + list(a.defaults)
    parts = []
    for i, (x, d) in enumerate(zip(pos, defaults)):
        parts.append(_arg(x, d))
        if a.posonlyargs and i == len(a.posonlyargs) - 1:
            parts.append("/")
    if a.vararg:
        parts.append("*" + _arg(a.vararg))
    elif a.kwonlyargs:
        parts.append("*")
    parts += [_arg(x, d) for x, d in zip(a.kwonlyargs, a.kw_defaults)]
    if a.kwarg:
        parts.append("**" + _arg(a.kwarg))
    if drop_first and parts and parts[0].split(":")[0].split("=")[0] in ("self", "cls"):
        parts = parts[1:]
    ret = " -> " + _short(ast.unparse(node.returns), 30) if node.returns else ""
    return f"{node.name}({', '.join(parts)}){ret}"


def _defs(body):
    """Class and function definitions of a body, also inside top-level if/try blocks."""
    for n in body:
        if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            yield n
        elif isinstance(n, ast.If):
            yield from _defs(n.body); yield from _defs(n.orelse)
        elif isinstance(n, ast.Try):
            yield from _defs(n.body)
            for h in n.handlers: yield from _defs(h.body)
            yield from _defs(n.orelse)


def _code_hash(node):
    """Hash of a function's code. Its docstring is left out, because the docstring is the description."""
    n = copy.deepcopy(node)
    b = n.body
    if b and isinstance(b[0], ast.Expr) and isinstance(getattr(b[0], "value", None), ast.Constant) and isinstance(b[0].value.value, str):
        n.body = b[1:] or [ast.Pass()]
    return _h(ast.dump(n, include_attributes=False))


def _sym(node, rel, prefix, in_class):
    doc = ast.get_docstring(node)
    qual = prefix + node.name
    is_cls = isinstance(node, ast.ClassDef)
    if is_cls:
        bases = ", ".join(_short(ast.unparse(b), 30) for b in node.bases)
        sig = f"{node.name}({bases})" if bases else node.name
    else:
        sig = signature(node, drop_first=in_class)
    name = node.name
    s = {"id": f"{rel}::{qual}", "name": name, "kind": "class" if is_cls else ("method" if in_class else "function"),
         "sig": sig, "line": node.lineno, "end": node.end_lineno, "doc": doc, "children": [],
         "private": name.startswith("_") and name not in ("__init__", "__call__"),
         "exempt": name.startswith("__") and name != "__init__",
         "optional": name == "__init__"}
    if is_cls:
        s["children"] = [_sym(c, rel, qual + ".", True) for c in _defs(node.body)]
        s["hash"] = _h(sig + "|" + "|".join(c["sig"] for c in s["children"]))
    else:
        s["hash"] = _code_hash(node)
    return s


def parse(text, rel):
    """The module's docstring, symbols, line count and hash, or None when the code does not parse."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")   # old code has invalid escape sequences; they are not our business
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            return None
    syms = [_sym(c, rel, "", False) for c in _defs(tree.body)]
    return {"doc": ast.get_docstring(tree), "syms": syms, "lines": len(text.splitlines()),
            "hash": _h("|".join(s["kind"] + s["sig"] for s in syms))}
