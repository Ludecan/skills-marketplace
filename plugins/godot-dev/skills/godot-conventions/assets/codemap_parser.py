"""The GDScript parser of the code map: symbols, signatures, doc comments and hashes of `.gd` files.

The `engineering-core:codemap` engine loads this file. Its interface is in the code map contract
(`references/code-map-contract.md` in `engineering-core:project-instructions`). Standard library only.

The tree is file > inner `class` > `func`, `signal`, named `enum` and `@export var`. Plain `var` and
`const` are not shown. Names that start with `_` are private, except `_init`.

The doc comment of a symbol is, in this order of preference:
  1. the `##` doc comment directly above it (annotations can stand between), the Godot syntax;
  2. for a `func` or a `class`, the comment lines directly after its declaration, inside the body.
The doc comment of a file is the first comment block of its header (before or after `class_name`,
`extends` and `@tool`) that is not the `##` doc comment of a member.

The hash says what a one-liner described. It includes the doc comment: a one-liner goes stale when the
doc comment changes.
  func, signal, enum, var  its code without other comments, and its doc comment
  class                    its doc comment, its declaration and the signatures of its members
  file                     its doc comment, its `class_name`, its `extends` and the signatures of its top-level members
"""
import hashlib, re

NAME = "gdscript"
EXTENSIONS = (".gd",)
SIG_MAX = 140

_HEADER = re.compile(r"(class_name\s+\w+(\s+extends\s+.+)?|extends\s+.+|@tool|@icon\(.*\)|@static_unload|@abstract)$")
_FUNC = re.compile(r"(static\s+)?func\s+([A-Za-z_]\w*)\s*\(")
_CLASS = re.compile(r"class\s+([A-Za-z_]\w*)\s*(extends\s+([^:]+?))?\s*:")
_SIGNAL = re.compile(r"signal\s+([A-Za-z_]\w*)")
_ENUM = re.compile(r"enum\s+([A-Za-z_]\w*)\s*\{")
_VAR = re.compile(r"var\s+([A-Za-z_]\w*)")
_ANNOTATION = re.compile(r"@[A-Za-z_]\w*")


def skip_file(name):
    """Test scripts need no one-liners."""
    return name.startswith("test_")


def _h(text):
    return hashlib.sha1(text.encode()).hexdigest()[:10]


# ---------------------------------------------------------------- lines
def _indent(line):
    return len(line.expandtabs(4)) - len(line.expandtabs(4).lstrip())


def scan(text):
    """Split the code into logical lines; None when a bracket or a string does not close.

    Returns (phys, logical). phys[n] is ("blank" | "comment" | "code", indent, comment text) for line n
    (1-based, phys[0] unused). A logical line is a dict {"start", "end", "indent", "code", "mask"}: the
    code without comments, and the same code with the inside of every string masked, so that brackets
    and colons in strings do not count.
    """
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    phys = [None]
    logical = []
    quote, depth, cur = None, 0, None
    for n, line in enumerate(lines, 1):
        if cur is None:
            cur = {"start": n, "end": n, "indent": _indent(line), "code": [], "mask": []}
        code, mask, i, comment = [], [], 0, None
        while i < len(line):
            ch = line[i]
            if quote:
                if ch == "\\":
                    code.append(line[i:i + 2]); mask.append("xx"[:len(line[i:i + 2])]); i += 2; continue
                if line.startswith(quote, i):
                    code.append(quote); mask.append(quote); i += len(quote); quote = None; continue
                code.append(ch); mask.append("x"); i += 1; continue
            if ch == "#":
                comment = line[i:]
                break
            if ch in "\"'":
                quote = ch * 3 if line.startswith(ch * 3, i) else ch
                code.append(quote); mask.append(quote); i += len(quote); continue
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth = max(depth - 1, 0)
            code.append(ch); mask.append(ch); i += 1
        if quote and len(quote) == 1:   # a one-line string does not close: the file does not parse
            return None
        piece, mpiece = "".join(code), "".join(mask)
        has_code = bool(piece.strip())
        if not cur["code"] and not has_code and not quote:
            phys.append(("comment", _indent(line), comment) if comment is not None else ("blank", 0, None))
            cur = None
            continue
        phys.append(("code", _indent(line), None) if not cur["code"] else ("cont", _indent(line), None))
        cur["code"].append(piece); cur["mask"].append(mpiece); cur["end"] = n
        cont = piece.rstrip().endswith("\\")
        if cont:
            cur["code"][-1] = piece.rstrip()[:-1]; cur["mask"][-1] = mpiece.rstrip()[:-1]
        if quote or depth > 0 or cont:
            continue
        pieces = [_trim(c, m) for c, m in zip(cur["code"], cur["mask"])]
        cur["code"] = " ".join(c for c, _ in pieces).strip()
        cur["mask"] = " ".join(m for _, m in pieces).strip()
        assert len(cur["code"]) == len(cur["mask"])
        logical.append(cur)
        cur = None
    if quote or depth > 0:
        return None
    return phys, logical


def _trim(code, mask):
    """Strip the spaces around a piece of code, and the same characters of its mask."""
    lead = len(code) - len(code.lstrip())
    end = len(code.rstrip())
    return code[lead:end], mask[lead:end]


def _close(mask, start):
    """Index of the bracket that closes the one at `start`."""
    depth = 0
    for i in range(start, len(mask)):
        if mask[i] in "([{":
            depth += 1
        elif mask[i] in ")]}":
            depth -= 1
            if depth == 0:
                return i
    return len(mask) - 1


def _annotations(code, mask):
    """(annotations, rest of the code): `@export_range(1, 10) var x` gives (["@export_range(1, 10)"], "var x")."""
    anns = []
    while True:
        m = _ANNOTATION.match(mask)
        if not m:
            return anns, code, mask
        end = m.end()
        if end < len(mask) and mask[end] == "(":
            end = _close(mask, end) + 1
        anns.append(code[:end])
        code, mask = code[end:].lstrip(), mask[end:].lstrip()


def _norm(s):
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"([(\[{])\s+", r"\1", s)
    s = re.sub(r",?\s+([)\]}])", r"\1", s)
    return s if len(s) <= SIG_MAX else s[: SIG_MAX - 1] + "…"


# ---------------------------------------------------------------- doc comments
def _comment_text(raw):
    t = raw.lstrip("#")
    return t[1:] if t.startswith(" ") else t


def _join(texts):
    """Comment lines to doc text: an empty comment line starts a new paragraph."""
    out = "\n".join(t.rstrip() for t in texts).strip()
    return re.sub(r"\n\s*\n", "\n\n", out) or None


def _doc_above(phys, line, used):
    """The `##` block that ends directly above `line`."""
    texts, n = [], line - 1
    while n >= 1 and phys[n][0] == "comment" and phys[n][2].startswith("##") and n not in used:
        texts.insert(0, _comment_text(phys[n][2])); n -= 1
    return _join(texts)


def _doc_inside(phys, line, level, of_class=False):
    """The comment lines directly after `line`, indented more than the declaration.

    In a class, a `##` block that runs straight into a member is the doc comment of that member.
    """
    texts, n = [], line + 1
    while n < len(phys) and phys[n][0] == "comment" and phys[n][1] > level:
        texts.append(phys[n][2]); n += 1
    if of_class and texts and all(t.startswith("##") for t in texts) and n < len(phys) and phys[n][0] == "code":
        return None
    return _join(_comment_text(t) for t in texts)


def _file_doc(phys, logical):
    """The first comment block of the header, and the lines it uses."""
    first_member = next((l["start"] for l in logical if not _HEADER.match(l["code"])), len(phys))
    n = 1
    while n < first_member:
        if phys[n][0] == "comment":
            block = []
            while n < len(phys) and phys[n][0] == "comment":
                block.append(n); n += 1
            if n == first_member and all(phys[b][2].startswith("##") for b in block):
                return None, set()   # the `##` doc comment of the first member
            return _join(_comment_text(phys[b][2]) for b in block), set(block)
        n += 1
    return None, set()


# ---------------------------------------------------------------- symbols
def _code_hash(logical, k, end_k):
    base = logical[k]["indent"]
    return _h("\n".join(f"{l['indent'] - base}:{_norm(l['code'])}" for l in logical[k:end_k]))


def _block(phys, logical, k, level, rel, prefix, in_class, used):
    """The symbols of the block at indent `level` from logical line k, and the index after the block."""
    syms, ann_start, pending = [], None, []
    while k < len(logical):
        ln = logical[k]
        if ln["indent"] < level:
            break
        end_k = k + 1
        while end_k < len(logical) and logical[end_k]["indent"] > ln["indent"]:
            end_k += 1
        anns, code, mask = _annotations(ln["code"], ln["mask"])
        if not code:   # annotations on their own line belong to the next declaration
            pending += anns; ann_start = ann_start or ln["start"]; k = end_k; continue
        anns, first, pending, ann_start = pending + anns, ann_start or ln["start"], [], None
        end = logical[end_k - 1]["end"]
        doc = _doc_above(phys, first, used)
        s = None
        m = _FUNC.match(mask)
        if m:
            name = m.group(2)
            close = _close(mask, m.end() - 1)
            colon = mask.find(":", close)
            sig = ("static " if m.group(1) else "") + _norm(code[m.start(2):colon if colon > 0 else len(code)])
            s = {"name": name, "kind": "method" if in_class else "function", "sig": sig,
                 "doc": doc or _doc_inside(phys, ln["end"], ln["indent"]), "children": [],
                 "hash": _code_hash(logical, k, end_k)}
            s["private"] = name.startswith("_") and name != "_init"
            s["optional"] = name == "_init"
        elif _CLASS.match(mask):
            m = _CLASS.match(mask)
            name, base = m.group(1), m.group(3)
            sig = f"{name}({_norm(code[m.start(3):m.end(3)])})" if base else name
            body = logical[k + 1]["indent"] if end_k > k + 1 else ln["indent"] + 1
            children, _ = _block(phys, logical, k + 1, body, rel, prefix + name + ".", True, used) if end_k > k + 1 else ([], 0)
            s = {"name": name, "kind": "class", "sig": sig, "doc": doc or _doc_inside(phys, ln["end"], ln["indent"], of_class=True),
                 "children": children, "hash": _h(sig + "|" + "|".join(c["sig"] for c in children)),
                 "private": name.startswith("_"), "optional": False}
        elif _SIGNAL.match(mask):
            name = _SIGNAL.match(mask).group(1)
            s = {"name": name, "kind": "signal", "sig": _norm(code)}
        elif _ENUM.match(mask):
            name = _ENUM.match(mask).group(1)
            s = {"name": name, "kind": "enum", "sig": _norm(code)}
        elif _VAR.match(mask) and any(a.startswith("@export") for a in anns):
            m = _VAR.match(mask)
            name = m.group(1)
            stop = mask.find("=")
            decl = code[:stop if stop > 0 else len(code)].rstrip(" :")
            s = {"name": name, "kind": "var", "sig": _norm(" ".join(a for a in anns if a.startswith("@export")) + " " + decl)}
        if s:
            s.setdefault("hash", _code_hash(logical, k, end_k))
            s.setdefault("doc", doc)
            s["hash"] = _h((s["doc"] or "") + "|" + s["hash"])   # a new doc comment makes the one-liner stale
            s.setdefault("children", [])
            s.setdefault("private", s["name"].startswith("_"))
            s.setdefault("optional", True)   # one-line members never need a one-liner
            s.update({"id": f"{rel}::{prefix}{s['name']}", "line": ln["start"], "end": end, "exempt": False})
            syms.append(s)
        k = end_k
    return syms, k


def parse(text, rel):
    """The file's doc comment, symbols, line count and hash, or None when the code does not parse."""
    scanned = scan(text)
    if scanned is None:
        return None
    phys, logical = scanned
    doc, used = _file_doc(phys, logical)
    syms, _ = _block(phys, logical, 0, 0, rel, "", False, used)
    header = "|".join(l["code"] for l in logical if _HEADER.match(l["code"]) and not l["code"].startswith("@icon"))
    return {"doc": doc, "syms": syms, "lines": len(phys) - 1,
            "hash": _h((doc or "") + "|" + header + "|" + "|".join(s["kind"] + s["sig"] for s in syms))}
