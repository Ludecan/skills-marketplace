"""The JavaScript parser of the code map: `.js` files and the inline scripts of `.html` files.

The `engineering-core:codemap` engine loads this file. Its interface is in the code map contract
(`references/code-map-contract.md` in `engineering-core:project-instructions`). Standard library only.

The tree is file > banner section > `function`, `class` and its methods, and `const f = (...) =>`. A
banner is a comment line such as `/* ===== state ===== */` or `// --- setup ---`. A section is not part
of an id: `app.js::render` stays the same when `render` moves to another section. Names that start with
`_` or `#` are private. Other code (objects, plain values, calls) is not shown.

The description of a symbol is, in this order of preference: the `/** ... */` JSDoc directly above it,
the `//` lines directly above it, then the comment at the end of its first line. A `.js` file is
described by its first comment block before any code, and an `.html` file by its `<title>`.

The scanner skips strings, template literals (with their `${...}` code), comments and regex literals.
In an `.html` file it reads only the classic and module `<script>` blocks without `src`, and keeps the
line numbers of the file. A file with an unclosed comment, string or bracket does not parse.

The hash says what a doc comment described (`check --since` compares it between two versions):
  function, method   its code, without comments
  class              its declaration and the signatures of its members
  file               the signatures of its top-level members
"""
import bisect, hashlib, re

NAME = "javascript"
EXTENSIONS = (".js", ".mjs", ".cjs", ".html", ".htm")
DOC_NAME = "doc comment"
SIG_MAX = 140

_ID = r"[A-Za-z_$#][\w$]*"
_FUNC = re.compile(r"(export\s+(default\s+)?)?(async\s+)?function\s*\*?\s*(" + _ID + r")\s*\(")
_CLASS = re.compile(r"(export\s+(default\s+)?)?class\s+(" + _ID + r")(\s+extends\s+([^{]+?))?\s*\{")
_ARROW = re.compile(r"(export\s+)?(const|let|var)\s+(" + _ID + r")\s*=\s*(async\s+)?(function\b\s*\*?\s*(" + _ID + r")?\s*\(|\(|(" + _ID + r")\s*=>)")
_IIFE_HEAD = r"\(\s*(async\s+)?(function\s*(" + _ID + r")?\s*\(\s*\)|\(\s*\)\s*=>)\s*\{"
_NAMESPACE = re.compile(r"(export\s+)?(const|let|var)\s+(" + _ID + r")\s*=\s*" + _IIFE_HEAD)
_IIFE = re.compile(r"[;!]?[ \t]*" + _IIFE_HEAD)   # [ \t], not \s: a line that holds only `;` must not reach the IIFE on the next line
_METHOD = re.compile(r"(static\s+)?(async\s+)?(\*\s*)?((get|set)\s+)?(" + _ID + r")\s*\(")
_RULE = re.compile(r"[=\-─━#*~_+]{3,}")
_RULE_EDGE = re.compile(r"^[=\-─━#*~_+]{3,}|[=\-─━#*~_+]{3,}$")
_REGEX_AFTER = set("(,=:[!&|?{};+-*%<>~^") | {""}
_REGEX_WORDS = {"return", "typeof", "case", "do", "else", "in", "of", "new", "delete", "void", "throw", "yield", "await", "instanceof"}
_JS_TYPES = {"", "text/javascript", "application/javascript", "module", "text/babel"}
_NOT_METHODS = {"if", "for", "while", "switch", "catch", "return", "function", "with"}


def skip_file(name):
    """Test files and minified files need no doc comments."""
    return bool(re.search(r"\.(test|spec|min)\.[cm]?js$", name)) or name.startswith("test_")


def _h(text):
    return hashlib.sha1(text.encode()).hexdigest()[:10]


# ---------------------------------------------------------------- html
def scripts_only(text):
    """The inline scripts of an HTML file, at their own offsets: every other character becomes a space."""
    out = [c if c == "\n" else " " for c in text]
    for m in re.finditer(r"<script\b([^>]*)>(.*?)</script\s*>", text, re.S | re.I):
        attrs = m.group(1)
        if re.search(r"\bsrc\s*=", attrs, re.I):
            continue
        t = re.search(r"\btype\s*=\s*[\"']?([^\"'\s>]+)", attrs, re.I)
        if (t.group(1).lower() if t else "") not in _JS_TYPES:
            continue
        out[m.start(2):m.end(2)] = text[m.start(2):m.end(2)]
    return "".join(out)


def html_title(text):
    """Return the text of the page's <title>, with spaces joined, or None."""
    m = re.search(r"<title[^>]*>(.*?)</title\s*>", text, re.S | re.I)
    return " ".join(m.group(1).split()) if m and m.group(1).strip() else None


# ---------------------------------------------------------------- scanner
def scan(text):
    """(mask, plain, comments), or None when a comment, string, template or bracket does not close.

    `mask` is the code with the inside of strings, templates and regex literals as `x` and comments as
    spaces. `plain` is the code with comments as spaces. Both keep every newline, so offsets and lines
    match the text. A comment is (start offset, end offset, kind "line" | "block" | "doc", text).
    """
    n = len(text)
    mask, plain, comments = list(text), list(text), []
    i, last, word = 0, "", ""            # last significant character and last word, for regex literals
    stack = []                           # "{" for a code brace, "${" for a template expression
    depth = 0

    def blank(a, b, both):
        for j in range(a, b):
            if text[j] != "\n":
                mask[j] = " " if both else "x"
                if both:
                    plain[j] = " "

    while i < n:
        c = text[i]
        if c == "/" and text.startswith("//", i):
            j = text.find("\n", i); j = n if j < 0 else j
            comments.append((i, j, "line", text[i + 2:j])); blank(i, j, True); i = j; continue
        if c == "/" and text.startswith("/*", i):
            j = text.find("*/", i + 2)
            if j < 0:
                return None
            kind = "doc" if text.startswith("/**", i) and not text.startswith("/**/", i) else "block"
            comments.append((i, j + 2, kind, text[i + 2:j])); blank(i, j + 2, True); i = j + 2; continue
        if c in "\"'":
            j = i + 1
            while j < n and text[j] != c:
                if text[j] == "\\":
                    j += 1
                elif text[j] == "\n":
                    return None
                j += 1
            if j >= n:
                return None
            blank(i + 1, j, False); last, word = "x", ""; i = j + 1; continue
        if c == "`" or (c == "}" and stack and stack[-1] == "${"):
            if c == "}":
                stack.pop()
            j = i + 1
            while j < n and text[j] != "`" and not text.startswith("${", j):
                j += 2 if text[j] == "\\" else 1
            if j >= n:
                return None
            blank(i + 1, j, False)
            if text[j] == "`":
                last, word = "x", ""; i = j + 1
            else:
                stack.append("${"); last, word = "{", ""; i = j + 2
            continue
        if c == "/" and (last in _REGEX_AFTER or word in _REGEX_WORDS):
            j, in_class = i + 1, False
            while j < n and (text[j] != "/" or in_class):
                if text[j] == "\\":
                    j += 1
                elif text[j] == "[":
                    in_class = True
                elif text[j] == "]":
                    in_class = False
                elif text[j] == "\n":
                    return None
                j += 1
            blank(i + 1, j, False)
            j += 1
            while j < n and text[j].isalpha():
                j += 1
            last, word = "x", ""; i = j; continue
        if c in "([{":
            depth += 1
            if c == "{":
                stack.append("{")
        elif c in ")]}":
            depth -= 1
            if c == "}" and stack:
                stack.pop()
            if depth < 0:
                return None
        if c.isalnum() or c in "_$":
            word = word + c if i > 0 and (text[i - 1].isalnum() or text[i - 1] in "_$") else c
            last = c
        elif not c.isspace():
            last, word = c, ""
        i += 1
    if depth != 0 or stack:
        return None
    return "".join(mask), "".join(plain), comments


# ---------------------------------------------------------------- the file
class _File:
    def __init__(self, text, mask, plain, comments):
        self.text, self.mask, self.plain, self.comments = text, mask, plain, comments
        self.starts = [0] + [m.end() for m in re.finditer("\n", text)]
        self.pairs, stack, self.depth = {}, [], []
        d = 0
        for i, c in enumerate(mask):
            if c in "([{":
                stack.append(i); d += 1
            elif c in ")]}":
                self.pairs[stack.pop()] = i; d -= 1
        line_depth, d, k = [], 0, 0
        for ln, start in enumerate(self.starts):   # bracket depth at the start of each line
            while k < start:
                if mask[k] in "([{":
                    d += 1
                elif mask[k] in ")]}":
                    d -= 1
                k += 1
            line_depth.append(d)
        self.line_depth = line_depth
        self.by_end_line = {self.line(c[1] - 1): c for c in comments}

    def depth_at(self, off):
        """Bracket depth just after offset off."""
        ln = self.line(off)
        d = self.line_depth[ln - 1]
        for c in self.mask[self.starts[ln - 1]:off + 1]:
            d += (c in "([{") - (c in ")]}")
        return d

    def line(self, off):
        """1-based line of an offset."""
        return bisect.bisect_right(self.starts, off)

    def line_text(self, ln, which):
        """Return line ln (1-based) of which: the text, its mask or its plain copy."""
        a = self.starts[ln - 1]
        b = self.starts[ln] - 1 if ln < len(self.starts) else len(self.text)
        return which[a:b]

    def own_line(self, c):
        """True when only spaces stand before the comment on its first line."""
        a = self.starts[self.line(c[0]) - 1]
        return not self.mask[a:c[0]].strip()

    def doc_above(self, ln):
        """The JSDoc or the `//` lines that end directly above line ln."""
        c = self.by_end_line.get(ln - 1)
        if not c or not self.own_line(c) or banner(c[3]) is not None:
            return None
        if c[2] == "doc":
            return _jsdoc(c[3])
        if c[2] != "line":
            return None
        texts, k = [], ln - 1
        while True:
            c = self.by_end_line.get(k)
            if not c or c[2] != "line" or not self.own_line(c) or banner(c[3]) is not None:
                break
            texts.insert(0, c[3][1:] if c[3].startswith(" ") else c[3]); k -= 1
        return _join(texts)

    def doc_trailing(self, ln):
        """Return the comment at the end of line ln, after code, or None."""
        for c in self.comments:
            if self.line(c[0]) == ln and not self.own_line(c):
                return " ".join(c[3].split()) or None
        return None


def banner(text):
    """The title of a banner comment (`===== state =====`), or None when the comment is not a banner."""
    t = text.strip().strip("*").strip()
    if not _RULE_EDGE.search(t):
        return None
    title = _RULE.sub(" ", t).strip(" -=*#~_+─━")
    return " ".join(title.split()) if title else ""


def _jsdoc(body):
    lines = [re.sub(r"^\s*\*? ?", "", l) for l in body.split("\n")]
    lines = [l for l in lines if not l.lstrip().startswith("@")] or lines
    return _join(lines)


def _join(texts):
    out = "\n".join(t.rstrip() for t in texts).strip()
    return re.sub(r"\n\s*\n", "\n\n", out) or None


def _norm(s):
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"([(\[{])\s+", r"\1", s)
    s = re.sub(r",?\s+([)\]}])", r"\1", s)
    return s if len(s) <= SIG_MAX else s[: SIG_MAX - 1] + "…"


def _statement_end(f, off):
    """Offset of the end of an expression statement that starts at off: the `;` or newline at its depth."""
    d = 0
    for i in range(off, len(f.mask)):
        c = f.mask[i]
        if c in "([{":
            d += 1
        elif c in ")]}":
            if d == 0:
                return i - 1
            d -= 1
        elif d == 0 and c in ";\n":
            return i
    return len(f.mask) - 1


def _sym(f, rel, prefix, name, kind, sig, start, end, decl_line, children=()):
    doc = f.doc_above(decl_line) or f.doc_trailing(decl_line)
    children = list(children)
    code = f.plain[start:end + 1]
    s = {"id": f"{rel}::{prefix}{name}", "name": name, "kind": kind, "sig": sig, "line": decl_line,
         "end": f.line(end), "doc": doc, "children": children, "private": name[0] in "_#",
         "exempt": False, "optional": name == "constructor"}
    s["hash"] = _h(sig + "|" + "|".join(c["sig"] for c in children)) if kind == "class" else _h(_norm(code))
    return s


def _members(f, rel, a, b, depth, prefix, in_class):
    """The declarations of the lines between offsets a and b whose bracket depth is `depth`."""
    out, ln, last_ln = [], f.line(a), f.line(b)
    while ln <= last_ln:
        if f.line_depth[ln - 1] != depth:
            ln += 1; continue
        lt = f.line_text(ln, f.mask)
        if not lt.strip():
            ln += 1; continue   # a blank or comment-only line holds no declaration: matching from it would hoist the next top-level IIFE once per line
        off0 = f.starts[ln - 1] + len(lt) - len(lt.lstrip())
        if off0 < a or off0 > b:
            ln += 1; continue
        rest = f.mask[off0:]
        s = None
        if in_class:
            m = _METHOD.match(rest)
            if m and m.group(6) not in _NOT_METHODS:
                p = off0 + m.end() - 1
                after = f.mask[f.pairs.get(p, p) + 1:]
                brace = f.pairs.get(p, p) + 1 + len(after) - len(after.lstrip())
                if after.lstrip().startswith("{") and brace in f.pairs:
                    pre = ("static " if m.group(1) else "") + (m.group(5) + " " if m.group(5) else "")
                    sig = pre + _norm(f.text[off0 + m.start(6):f.pairs[p] + 1])
                    s = _sym(f, rel, prefix, m.group(6), "method", sig, off0, f.pairs[brace], ln)
        elif _NAMESPACE.match(rest) or _IIFE.match(rest):
            m = _NAMESPACE.match(rest)
            brace = off0 + (m or _IIFE.match(rest)).end() - 1
            kids = _members(f, rel, brace + 1, f.pairs[brace] - 1, f.depth_at(brace), prefix + (m.group(3) + "." if m else ""), False)
            end = _statement_end(f, f.pairs[brace] + 1)
            if m:   # const Name = (() => { ... })(): a namespace, in the ids
                s = _sym(f, rel, prefix, m.group(3), "namespace", m.group(3), off0, end, ln, kids)
                s["hash"] = _h(s["sig"] + "|" + "|".join(c["sig"] for c in kids))
            else:   # (function () { ... })(): a wrapper, not in the ids
                out += kids
        else:
            m = _FUNC.match(rest) or None
            if m:
                p = off0 + m.end() - 1
                brace = f.mask.find("{", f.pairs.get(p, p))
                if brace in f.pairs:
                    s = _sym(f, rel, prefix, m.group(4), "function", _norm(f.text[off0 + m.start(4):f.pairs[p] + 1]), off0, f.pairs[brace], ln)
            elif _CLASS.match(rest):
                m = _CLASS.match(rest)
                brace = off0 + m.end() - 1
                name, base = m.group(3), m.group(5)
                sig = f"{name}({_norm(base)})" if base else name
                kids = _members(f, rel, brace + 1, f.pairs[brace] - 1, depth + 1, prefix + name + ".", True)
                s = _sym(f, rel, prefix, name, "class", sig, off0, f.pairs[brace], ln, kids)
            elif _ARROW.match(rest):
                m = _ARROW.match(rest)
                name = m.group(3)
                if m.group(7):                           # x => ...: the match ends after the arrow
                    params, arrow = m.group(7), off0 + m.end() - 2
                else:
                    p = off0 + m.end() - 1
                    params = f.text[p:f.pairs[p] + 1]
                    arrow = f.pairs[p] + 1
                after = f.mask[arrow:].lstrip()
                if m.group(5).startswith("function") or after.startswith("=>"):
                    body = arrow + (len(f.mask[arrow:]) - len(after)) + (0 if m.group(5).startswith("function") else 2)
                    nxt = f.mask[body:].lstrip()
                    brace = body + len(f.mask[body:]) - len(nxt)
                    end = f.pairs[brace] if nxt.startswith("{") and brace in f.pairs else _statement_end(f, brace)
                    sig = name + (params if params.startswith("(") else f"({params})")
                    s = _sym(f, rel, prefix, name, "function", _norm(sig), off0, end, ln)
        if s:
            out.append(s)
            ln = s["end"] + 1
        else:
            ln += 1
    return out


def _sections(f, rel, syms):
    """Group the top-level symbols under the banner comments of depth 0."""
    banners = []
    for c in f.comments:
        ln = f.line(c[0])
        if f.line_depth[ln - 1] == 0 and f.own_line(c):
            t = banner(c[3])
            if t:
                banners.append((ln, t))
    # three-line banners: a rule line, a title line, a rule line
    lines = {f.line(c[0]): c for c in f.comments if f.own_line(c) and c[2] == "line"}
    for ln, c in sorted(lines.items()):
        if banner(c[3]) == "" and ln + 2 in lines and banner(lines[ln + 2][3]) == "" and banner(lines[ln + 1][3]) is None:
            title = " ".join(lines[ln + 1][3].split())
            if title and f.line_depth[ln - 1] == 0:
                banners.append((ln, title))
    banners.sort()
    if not banners:
        return syms
    out, total = [], len(f.starts)
    head = [s for s in syms if s["line"] < banners[0][0]]
    out += head
    for i, (ln, title) in enumerate(banners):
        stop = banners[i + 1][0] - 1 if i + 1 < len(banners) else total
        kids = [s for s in syms if ln <= s["line"] <= stop]
        name = title.replace(".", " ")
        out.append({"id": f"{rel}::[{name}]", "name": f"[{name}]", "kind": "section", "sig": f"── {title} ──",
                    "line": ln, "end": max([stop] + [k["end"] for k in kids]) if kids else stop, "doc": None,
                    "children": kids, "private": False, "exempt": True, "optional": True, "transparent": True,
                    "hash": _h(title + "|" + "|".join(k["sig"] for k in kids))})
    return out


def parse(text, rel):
    """The file's description, symbols, line count and hash, or None when the code does not parse."""
    is_html = rel.lower().endswith((".html", ".htm"))
    code = scripts_only(text) if is_html else text
    if re.search(r"\.min\.[cm]?js$", rel):
        return {"doc": None, "syms": [], "lines": len(text.splitlines()), "hash": _h("")}
    scanned = scan(code)
    if scanned is None:
        return None
    f = _File(code, *scanned)
    syms = _sections(f, rel, _members(f, rel, 0, len(code) - 1, 0, "", False))
    if is_html:
        doc = html_title(text)
    else:
        first_code = len(f.mask) - len(f.mask.lstrip())
        lead = [c for c in f.comments if c[0] < first_code and banner(c[3]) is None and not c[3].startswith("!")]
        doc = _join((_jsdoc(c[3]) or "") if c[2] != "line" else (c[3][1:] if c[3].startswith(" ") else c[3]) for c in lead)
    flat = [k for s in syms for k in (s["children"] if s.get("transparent") else [s])]
    return {"doc": doc, "syms": syms, "lines": len(text.splitlines()),
            "hash": _h("|".join(s["kind"] + s["sig"] for s in flat))}
