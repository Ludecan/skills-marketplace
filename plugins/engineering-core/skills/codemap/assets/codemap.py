#!/usr/bin/env python3
"""codemap: a live outline of a codebase, for every language that has a code map parser. Stdlib only.

  codemap show  [PATH] [--depth N | --budget TOKENS] [--match REGEX] [--since REF] [--private]   outline of a folder, a module or one symbol
  codemap get   ID [ID ...] [--body]    signature and doc comment of each id, or its source lines (give every id you need in one call)
  codemap check [PATH] [--since REF]    public symbols with no doc comment; with --since, also the ones whose code changed and whose doc comment did not
  codemap parsers                       the parser of each file extension, and where it was found
  codemap ignore EXT [EXT ...] [--remove]   do not map the files with these extensions in this repo

A PATH is a folder (`pkg/sub`), a module (`pkg/mod.py`) or a symbol id (`pkg/mod.py::Class.method`).
The tree is folder > module > class > member. `--depth N` shows the first N kinds of thing below PATH:
for a folder, 1 is its folders (all the way down), 2 adds their modules, 3 adds the symbols, 4 their members.
`--match REGEX` keeps the lines that match, each under the lines above it; with no PATH it searches the whole repo
at the deepest depth: `show --match 'auto|moto|van'`.

The description of a thing is the first line of its doc comment (a module's docstring; a folder uses the doc
comment of its folder file, `__init__.py` in Python, or else the first line of its README). A symbol with no doc
comment shows its signature alone. Nothing is stored: the doc comments are the map.
`show --since REF` puts a `~` before the description of a symbol whose code changed since REF while its doc comment
did not: the description may be out of date.

Each language plugin ships a parser, `assets/codemap_parser.py` in one of its skills (usually
`<language>-conventions`). The engine loads the parsers of the skill folders next to its own, and never
from the repo it maps.

The file `.codemapignore` at the repo root lists path prefixes that need no doc comment, one per line, and
`*.EXT` lines for the code extensions the repo does not map (for example native code). An ignored
extension must have no parser here: then the repo would ignore code that the tool can read.
"""
import argparse, difflib, importlib.util, os, re, subprocess, sys

BASE_SKIP_DIRS = {"node_modules", "build", "dist"}
IGNORE_FILE = ".codemapignore"
PARSER_FILE = "codemap_parser.py"
MATCH_MAX = 80          # lines `show --match` prints before it asks to narrow the pattern
SUMMARY_MAX = 100       # characters of a description
MIN_LINES = 3           # a function shorter than this does not need a doc comment
STALE = set()          # with `show --since`: the ids whose code changed and whose doc comment did not
ONLY = None             # with `show --match`: says whether a file can hold a match, so the others are not parsed
PARSERS = {}            # extension -> parser module
IGNORED = set()         # extensions this repo does not map: the `*.EXT` lines of IGNORE_FILE
FOUND = []              # (extensions, name, path, extensions it serves) of every parser file found
SKIP_DIRS = set(BASE_SKIP_DIRS)
SKIP_DIR_SUFFIXES = ()
# Source extensions that are code: a file with one of them and no parser is named by `check`.
CODE_EXTENSIONS = (".py", ".gd", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".kt",
                   ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".rb", ".php", ".swift", ".lua", ".scala")


# ---------------------------------------------------------------- the parsers
def _version_key(name):
    return tuple(int(x) if x.isdigit() else -1 for x in re.split(r"[.\-+]", name))


def _is_plugin(path):
    return os.path.isfile(os.path.join(path, ".claude-plugin", "plugin.json"))


def skill_roots():
    """Folders of skills to search for parsers, closest first.

    The engine's own skills folder comes first: it holds the `.agents/skills` links and the skills a project
    copies. When that folder belongs to a plugin, the other plugins next to it follow: `plugins/<p>/skills`
    in a marketplace checkout, and the highest `<p>/<version>/skills` in a plugin cache. The path is not
    resolved through links, so the folders found are the ones the agent installed.
    """
    skills = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    roots = [skills]
    plugin = os.path.dirname(skills)
    if _is_plugin(plugin):
        parent = os.path.dirname(plugin)
        if re.fullmatch(r"\d+(\.\d+)*([.\-+].*)?", os.path.basename(plugin)):   # <marketplace>/<p>/<version>
            market = os.path.dirname(parent)
            for p in sorted(os.listdir(market)):
                d = os.path.join(market, p)
                vers = [v for v in os.listdir(d) if _is_plugin(os.path.join(d, v))] if os.path.isdir(d) else []
                if vers:
                    roots.append(os.path.join(d, max(vers, key=_version_key), "skills"))
        else:                                                                    # plugins/<p>
            roots += [os.path.join(parent, p, "skills") for p in sorted(os.listdir(parent)) if _is_plugin(os.path.join(parent, p))]
    seen, out = set(), []
    for r in roots:
        k = os.path.normpath(r)
        if k not in seen and os.path.isdir(r):
            seen.add(k); out.append(r)
    return out


def load_parsers():
    """Load every parser found. For each extension the closest parser wins.

    No bytecode is written: the parsers live in skill folders, often a shared checkout or a plugin cache.
    """
    global SKIP_DIR_SUFFIXES
    sys.dont_write_bytecode = True
    seen = set()
    for root in skill_roots():
        for skill in sorted(os.listdir(root)):
            path = os.path.join(root, skill, "assets", PARSER_FILE)
            if not os.path.isfile(path) or os.path.realpath(path) in seen:
                continue
            seen.add(os.path.realpath(path))
            spec = importlib.util.spec_from_file_location(f"codemap_parser_{len(seen)}", path)
            mod = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(mod)
            except Exception as e:
                if os.environ.get("CODEMAP_DEBUG"):
                    raise
                fail(f"the parser {path} does not load ({type(e).__name__}: {e}): fix it, or remove the skill "
                     f"that holds it (CODEMAP_DEBUG=1 prints the traceback)")
            exts = tuple(e for e in mod.EXTENSIONS if e not in PARSERS)
            FOUND.append((tuple(mod.EXTENSIONS), getattr(mod, "NAME", skill), path, exts))
            for e in exts:
                PARSERS[e] = mod
            SKIP_DIRS.update(getattr(mod, "SKIP_DIRS", ()))
            SKIP_DIR_SUFFIXES += tuple(getattr(mod, "SKIP_DIR_SUFFIXES", ()))


def parser_for(name):
    return PARSERS.get(os.path.splitext(name)[1])


def is_code(name):
    return os.path.splitext(name)[1] in PARSERS


def folder_files():
    return {m.FOLDER_FILE for m in PARSERS.values() if getattr(m, "FOLDER_FILE", None)}


REPO = {"root": None, "files": None, "dirs": None}   # git's view of the repo, when --root is in one

# A diff the engine parses must not depend on the user's git config: quoted non-ASCII paths, other
# prefixes (diff.noprefix, diff.mnemonicPrefix), colour or an external diff tool would each make the
# `+++ b/` lines not match, and `check --since` would report a clean repo.
DIFF = ["-c", "core.quotePath=false", "diff", "--no-color", "--no-ext-diff", "--no-textconv",
        "--src-prefix=a/", "--dst-prefix=b/"]


def git(root, *args, paths=False):
    """Run git in root and read its output as UTF-8, which git writes whatever the locale is.

    With paths, the output is file names: bytes that are not UTF-8 stay as the file system has them."""
    return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, encoding="utf-8",
                          errors="surrogateescape" if paths else "replace")


def load_repo(root):
    """Read the files that git tracks, or would track (untracked and not ignored).

    Ignored files, the contents of submodules and nested repositories are then not part of the map.
    Outside a git repository, every file counts.
    """
    REPO["root"] = root
    run = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", paths=True)
    if run.returncode != 0:
        return
    files = {f for f in run.stdout.split("\0") if f and not f.endswith("/")}   # "dir/" is a nested repository
    dirs = {"."}
    for f in files:
        d = os.path.dirname(f)
        while d and d not in dirs:
            dirs.add(d); d = os.path.dirname(d)
    REPO["files"], REPO["dirs"] = files, dirs


def rel_posix(path, root):
    """The path relative to root, written with `/` on every system (git and the ids use `/`)."""
    return os.path.relpath(path, root).replace(os.sep, "/")


def in_repo(path, is_dir):
    """True when git counts this absolute path as part of the repo (always, outside git)."""
    if REPO["files"] is None:
        return True
    rel = rel_posix(path, REPO["root"])
    return rel in (REPO["dirs"] if is_dir else REPO["files"])


def _skip_dir(d, suffixes=True):
    return d.startswith(".") or d in SKIP_DIRS or (suffixes and d.endswith(SKIP_DIR_SUFFIXES))


# ---------------------------------------------------------------- parsing
_cache = {}


def parse(path, rel):
    """The parser's view of a file: {"doc", "syms", "lines", "hash"}, or None when it does not parse."""
    if path not in _cache:
        m = parser_for(path)
        _cache[path] = run_parser(m, open(path, encoding="utf-8", errors="replace").read(), rel) if m else None
    return _cache[path]


class ParserError(Exception):
    """A language parser raised on a file: a bug in the parser, which the message must tie to the file."""


def run_parser(m, text, rel):
    """Parse text with the parser module m; an exception becomes a ParserError that names the parser and the file."""
    try:
        return m.parse(text, rel)
    except Exception as e:
        if os.environ.get("CODEMAP_DEBUG"):
            raise
        raise ParserError(f"the {getattr(m, 'NAME', m.__file__)} parser failed on `{rel}` ({type(e).__name__}: {e})") from e


def visible(s, private):
    return private or not s["private"]


def is_folder_file(rel, p):
    """A folder file with no symbols (an empty `__init__.py`) needs no description of its own."""
    return os.path.basename(rel) in folder_files() and not p["syms"]


# ---------------------------------------------------------------- folders
def entries(path):
    """Return the mapped subfolders and code files of a folder, sorted."""
    names = sorted(os.listdir(path))
    dirs = [n for n in names if os.path.isdir(os.path.join(path, n)) and not _skip_dir(n) and in_repo(os.path.join(path, n), True)]
    files = [n for n in names if is_code(n) and os.path.isfile(os.path.join(path, n)) and in_repo(os.path.join(path, n), False)]
    return dirs, files


def has_code(path):
    """Return True if the folder holds a mapped code file at any depth."""
    for dp, dn, fn in os.walk(path):
        dn[:] = [d for d in dn if not _skip_dir(d, suffixes=False) and in_repo(os.path.join(dp, d), True)]
        if any(is_code(f) and in_repo(os.path.join(dp, f), False) for f in fn):
            return True
    return False


def dir_id(rel):
    return rel + "/"


# ---------------------------------------------------------------- the tree
def show_dir(root, rel, depth, private, out, ind=0):
    """Append the outline lines of a folder to out: its folders, all the way down, and from depth 2 its modules.

    The depth counts kinds of thing, not levels of the tree: 1 is folders, 2 adds modules, 3 adds symbols."""
    dirs, files = entries(os.path.join(root, rel) if rel else root)
    for d in dirs:
        r = f"{rel}/{d}" if rel else d
        if not has_code(os.path.join(root, r)):
            continue
        out.append(f"{'  ' * ind}{d}/  {dir_desc(root, r)[0]}".rstrip())
        if depth < 2:
            nd, nf = entries(os.path.join(root, r))
            out[-1] += f"  [{len(nd)} folders, {len(nf)} modules]"
        show_dir(root, r, depth, private, out, ind + 1)
    if depth >= 2:
        for f in files:
            if f in folder_files() and rel:
                continue   # its doc comment is the folder's description
            if ONLY and not ONLY(f"{rel}/{f}" if rel else f):
                continue
            show_file(root, f"{rel}/{f}" if rel else f, depth - 1, private, out, ind)


def show_file(root, rel, depth, private, out, ind=0):
    """Append the outline lines of a module to out: its description, member counts and members."""
    p = parse(os.path.join(root, rel), rel)
    if p is None:
        out.append(f"{'  ' * ind}{os.path.basename(rel)}  [syntax error, not parsed]"); return
    top = [s for s in p["syms"] if visible(s, private)]
    head = f"{'  ' * ind}{os.path.basename(rel)}  {mod_desc(root, rel)[0]}".rstrip()
    if depth > 1:
        out.append(head)
        for s in top:
            show_sym(s, depth - 1, private, out, ind + 1)
    else:
        flat = [k for s in top for k in ([s] + [c for c in s["children"] if visible(c, private)] if s.get("transparent") else [s])]
        nc = sum(s["kind"] == "class" for s in flat)
        nf = sum(s["kind"] in ("function", "method") for s in flat)
        other = {}
        for s in flat:
            if s["kind"] not in ("class", "function", "method"):
                other[s["kind"]] = other.get(s["kind"], 0) + 1
        out.append(head + f"  [{nc} classes, {nf} functions" + "".join(f", {n} {k}s" for k, n in sorted(other.items())) + "]")


def show_sym(s, depth, private, out, ind):
    """Append the outline line of a symbol to out, and of its members while depth allows."""
    mark = "class " if s["kind"] == "class" else ""
    tilde = "~ " if s["id"] in STALE else ""
    out.append(f"{'  ' * ind}{mark}{s['sig']}  L{s['line']}-{s['end']}  {tilde}{describe(s['id'], s['hash'], s['doc'])[0]}".rstrip())
    kids = [c for c in s["children"] if visible(c, private)]
    if depth > 1:
        for c in kids:
            show_sym(c, depth - 1, private, out, ind + 1)
    elif kids:
        out[-1] += f"  [{len(kids)} members]"


def find_symbol(root, sid):
    """Return the symbol with the id `path::Name.member`, looking through transparent nodes, or None."""
    rel, _, qual = sid.partition("::")
    p = parse(os.path.join(root, rel), rel)
    if p is None:
        return None
    cur, found = p["syms"], None
    for part in qual.split("."):
        found = _named(cur, part)
        if found is None:
            return None
        cur = found["children"]
    return found


def _named(syms, name):
    """The symbol called name, also inside a transparent node (a section that is not part of the ids)."""
    for s in syms:
        if s["name"] == name:
            return s
    for s in syms:
        if s.get("transparent"):
            found = _named(s["children"], name)
            if found:
                return found
    return None


def walk_syms(syms):
    """Yield every symbol of a tree, members after their parent."""
    for s in syms:
        yield s
        yield from walk_syms(s["children"])


def walk_files(root, base="", want=is_code):
    """Yield the mapped files under base (relative to root) that want accepts, in sorted order."""
    start = os.path.join(root, base)
    if os.path.isfile(start):
        if want(base):
            yield base
        return
    for dp, dn, fn in os.walk(start):
        dn[:] = [d for d in sorted(dn) if not _skip_dir(d) and in_repo(os.path.join(dp, d), True)]
        for f in sorted(fn):
            if want(f) and in_repo(os.path.join(dp, f), False):
                yield rel_posix(os.path.join(dp, f), root)


def walked(root, rel, base=""):
    """True when walk_files(root, base) visits the file rel: the same skipped folders, git scope and PATH."""
    base = os.path.normpath(base).replace(os.sep, "/") if base else ""
    base = "" if base == "." else base
    if base and rel != base and not rel.startswith(base + "/"):
        return False
    below = rel[len(base) + 1:] if base and rel != base else ("" if base else rel)
    d = os.path.join(root, base)
    for part in below.split("/")[:-1]:
        d = os.path.join(d, part)
        if _skip_dir(part) or not in_repo(d, True):
            return False
    return in_repo(os.path.join(root, rel), False)


def walk_dirs(root, base=""):
    """Yield the mapped folders under base that hold code, relative to root."""
    start = os.path.join(root, base)
    for dp, dn, fn in os.walk(start):
        dn[:] = [d for d in sorted(dn) if not _skip_dir(d) and in_repo(os.path.join(dp, d), True)]
        rel = rel_posix(dp, root)
        if rel != "." and has_code(dp):
            yield rel


# ---------------------------------------------------------------- the ignore file
def ignore_lines(root):
    """Return the entries of IGNORE_FILE, without blank lines and comments."""
    f = os.path.join(root, IGNORE_FILE)
    return [l.strip() for l in open(f, encoding="utf-8") if l.strip() and not l.startswith("#")] if os.path.exists(f) else []


def load_ignored(root):
    """Read the `*.EXT` lines of IGNORE_FILE. It is an error to ignore an extension that has a parser."""
    IGNORED.clear()
    IGNORED.update(l[1:] for l in ignore_lines(root) if l.startswith("*."))
    clash = sorted(IGNORED & set(PARSERS))
    if clash:
        sys.exit(f"codemap: {IGNORE_FILE} ignores {' '.join(clash)}, but a parser reads these files: remove the line, "
                 f"or list the paths that need no doc comment instead")


def cmd_ignore(a, root):
    """Run `ignore`: add or remove `*.EXT` lines in IGNORE_FILE; a parsed extension cannot be ignored."""
    exts = ["." + e.lstrip("*.") for e in a.exts]
    bad = [e for e in exts if not re.fullmatch(r"\.[A-Za-z0-9_+-]+", e)]
    if bad:
        sys.exit(f"not an extension: {', '.join(bad)} (write .cpp or cpp)")
    parsed = [e for e in exts if e in PARSERS]
    if parsed and not a.remove:
        sys.exit(f"a parser reads {' '.join(parsed)} files: they cannot be ignored. List the paths that need no doc comment in {IGNORE_FILE}")
    path = os.path.join(root, IGNORE_FILE)
    lines = open(path, encoding="utf-8").read().splitlines() if os.path.exists(path) else []
    if a.remove:
        lines = [l for l in lines if l.strip() not in {"*" + e for e in exts}]
    else:
        lines += ["*" + e for e in exts if e not in IGNORED]
    open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n" if lines else "")
    load_ignored(root)
    print(f"ignored in this repo: {' '.join(sorted(IGNORED)) or '(none)'}")


# ---------------------------------------------------------------- errors: each says the cause and what to do

def fail(msg):
    """Stop with an error that says what is wrong and, in the message, what to do about it."""
    sys.exit(f"codemap: {msg}")


def suggest(root, what, limit=5):
    """Return up to `limit` paths or ids of the repo that look like `what` (a path, an id or a bare name)."""
    path, _, qual = what.partition("::")
    name = (qual or path).split(".")[-1] if qual else os.path.splitext(os.path.basename(path))[0]
    files = list(walk_files(root, ""))
    out = [f for f in files if os.path.splitext(os.path.basename(f))[0] == name]
    out += difflib.get_close_matches(path, files, n=limit, cutoff=0.6)
    if len(out) < limit and name:
        for rel in files:
            p = parse(os.path.join(root, rel), rel)
            out += [s["id"] for s in walk_syms(p["syms"]) if s["name"] == name] if p else []
            if len(out) >= limit * 3:
                break
    seen = []
    for o in out:
        if o not in seen:
            seen.append(o)
    return seen[:limit]


def not_found_hint(root, what):
    """Return the sentence that follows `no such thing`: what an id looks like, and the closest ones in this repo."""
    near = suggest(root, what)
    s = " Did you mean: " + ", ".join(f"`{n}`" for n in near) + "?" if near else ""
    return (f"A path is a folder (`pkg/sub`), a module (`pkg/mod.py`) or a symbol id (`pkg/mod.py::Class.method`).{s} "
            f"To find a name, run `codemap show --match NAME`.")


def check_path(root, path):
    """Stop with a clear error when PATH names no folder, module or symbol of the repo."""
    if not path:
        return
    rel = path.partition("::")[0]
    full = os.path.join(root, rel)
    if not os.path.exists(full) or not in_repo(full, os.path.isdir(full)):
        fail(f"`{path}` is not a folder, module or symbol of this repo (the paths are relative to {root}, and only the files git tracks count). " + not_found_hint(root, path))
    if "::" in path and find_symbol(root, path) is None:
        fail(f"module `{rel}` has no symbol `{path.partition('::')[2]}`. Run `codemap show {rel} --depth 3` to list its symbols, or `codemap show --match NAME`.")


# ---------------------------------------------------------------- show, get, check
def render(root, path, depth, private):
    """Return the outline lines of a folder, a module or a symbol, depth levels below it."""
    out = []
    if "::" in path:   # the line of the symbol itself, then depth levels of members
        s = find_symbol(root, path)
        if not s:
            fail(f"`{path}` is not a symbol of this repo. " + not_found_hint(root, path))
        show_sym(s, depth + 1, private, out, 0)
    elif path and os.path.isfile(os.path.join(root, path)):
        show_file(root, path, depth + 1, private, out)
    else:
        if path:   # the line of the folder itself, then its contents
            out.append(f"{path}/  {dir_desc(root, path)[0]}".rstrip())
            if depth < 2:
                nd, nf = entries(os.path.join(root, path))
                out[-1] += f"  [{len(nd)} folders, {len(nf)} modules]"
        show_dir(root, path, depth, private, out, 1 if path else 0)
    return "\n".join(out)


def _pathspecs(exts):
    return ["*" + e for e in sorted(exts)]


def changed_ranges(root, ref):
    """Return {file: [(first, last) line]} of the changes since ref, or None if git cannot diff."""
    run = git(root, *DIFF, "-U0", ref, "--", *_pathspecs(PARSERS), paths=True)
    if run.returncode != 0:   # not a git repository, or an unknown ref: a silent empty diff would look like "0 issues"
        return None
    out = run.stdout
    ranges, cur = {}, None
    for l in out.splitlines():
        if l.startswith("+++ b/"):
            cur = l[6:]; ranges[cur] = []
        elif l.startswith("+++ /dev/null"):
            cur = None   # a deleted file: its hunks belong to no file, not to the previous one
        elif l.startswith("@@") and cur:
            m = re.search(r"\+(\d+)(?:,(\d+))?", l)
            start, n = int(m.group(1)), int(m.group(2) or 1)
            ranges[cur].append((start, start + max(n, 1) - 1))
    return ranges


def no_parser(root, path, ref):
    """Return {extension: count} of the code files under path that no parser reads.

    With ref, only the files changed since ref count."""
    want = lambda f: os.path.splitext(f)[1] in CODE_EXTENSIONS and not is_code(f) and os.path.splitext(f)[1] not in IGNORED
    if ref:
        run = git(root, *DIFF, "--name-only", "-z", ref, "--", *_pathspecs(CODE_EXTENSIONS), paths=True)
        files = [f for f in run.stdout.split("\0") if f and want(f) and walked(root, f, path)] if run.returncode == 0 else []
    else:
        files = list(walk_files(root, path, want))
    count = {}
    for f in files:
        e = os.path.splitext(f)[1]; count[e] = count.get(e, 0) + 1
    return count


def own_ranges(s):
    """Return the line ranges of a symbol without its members.

    Line ranges of a symbol without its members: an edit inside a method does not touch the class itself."""
    if not s["children"]:
        return [(s["line"], s["end"])]
    out, start = [], s["line"]
    for c in sorted(s["children"], key=lambda c: c["line"]):
        if c["line"] > start:
            out.append((start, c["line"] - 1))
        start = max(start, c["end"] + 1)
    if start <= s["end"]:
        out.append((start, s["end"]))
    return out


# ---------------------------------------------------------------- descriptions: the first line of the doc comment
def first_line(doc):
    """Return the first non-empty line of a doc comment, cut to SUMMARY_MAX characters ("" when there is none)."""
    for l in (doc or "").splitlines():
        l = l.strip()
        if l:
            return l if len(l) <= SUMMARY_MAX else l[:SUMMARY_MAX - 1].rstrip() + "…"
    return ""


def describe(i, h, doc):
    """Return (text, state) of a symbol: the first line of its doc comment. State is fresh with a doc comment, else none."""
    t = first_line(doc)
    return (t, "fresh" if t else "none")


def readme_line(path):
    """Return the first line of text of the README of a folder ("" when it has none), without Markdown marks."""
    try:
        names = sorted(n for n in os.listdir(path) if n.lower().startswith("readme") and os.path.isfile(os.path.join(path, n)))
        for l in open(os.path.join(path, names[0]), encoding="utf-8", errors="replace").read().splitlines()[:60] if names else []:
            l = l.strip()
            if not l or l.startswith(("![", "[!", "<", "```", "---", "===", "|", ".. ")):
                continue
            l = l.lstrip("#*> ").strip()
            if re.search(r"\w", l):
                return first_line(l)
    except OSError:
        pass
    return ""


def dir_desc(root, rel):
    """Return (text, state) of a folder: the first line of the doc comment of its folder file, else of its README."""
    for ff in sorted(folder_files()):
        init = os.path.join(root, rel, ff)
        if os.path.exists(init):
            t = first_line((parse(init, rel + "/" + ff) or {}).get("doc"))
            if t:
                return (t, "fresh")
    t = readme_line(os.path.join(root, rel))
    return (t, "fresh" if t else "none")


def mod_desc(root, rel):
    """Return (text, state) of a module: the first line of its doc comment."""
    p = parse(os.path.join(root, rel), rel)
    return describe(rel, p["hash"], p["doc"]) if p else ("", "none")


DESCRIBE_SKIP = {"tests", "test", "testing", "examples", "docs", "doc", "benchmarks", "asv_bench", "scripts", "extern", "_vendor", "vendored", "packages"}


def skip_describe(root, rel):
    """Test, doc and vendored paths need no doc comment. A `.codemapignore` file lists more path prefixes."""
    parts = rel.split("/")
    m = parser_for(parts[-1])
    if any(x in DESCRIBE_SKIP for x in parts[:-1]) or (m and hasattr(m, "skip_file") and m.skip_file(parts[-1])):
        return True
    return any(rel.startswith(l) for l in ignore_lines(root) if not l.startswith("*."))


# ---------------------------------------------------------------- show, get
def fit(root, path, budget, private):
    """Return the deepest outline that fits in about `budget` tokens (4 characters each), and a note if even depth 1 is over."""
    best, last, note = render(root, path, 1, private), 0, ""
    if len(best) / 4 > budget:   # even depth 1 does not fit: say so, so a long outline does not look intended
        note = f"the outline of {path or '.'} is about {len(best) // 4} tokens at depth 1, over --budget {budget}: show a narrower path"
    for d in range(2, 9):
        text = render(root, path, d, private)
        if len(text) / 4 > budget or len(text) == last:
            break
        best, last = text, len(text)
    return best, note


def match_lines(text, pattern):
    """Return the lines of an outline that match the regex, each under the lines of the folders and symbols above it."""
    try:
        rx = re.compile(pattern, re.I)
    except re.error as e:
        sys.exit(f"codemap: not a regular expression: {pattern} ({e})")
    lines = text.splitlines()
    ind = lambda l: len(l) - len(l.lstrip())
    keep = set()
    for i, l in enumerate(lines):
        if rx.search(l):
            keep.add(i)
            want = ind(l)
            for j in range(i - 1, -1, -1):   # the ancestors: the nearest lines above with less indent
                if ind(lines[j]) < want:
                    keep.add(j); want = ind(lines[j])
    return "\n".join(lines[i] for i in sorted(keep))


def file_filter(pattern):
    """Return a function that says whether a file text can hold a match of the regex, or None when it cannot tell.

    A dot may join a class and a member (`Box.get`), which sit in different lines of a file, so each
    alternative of the pattern is split at its dots (not at `.*`) and a file must hold every part. Anchors are dropped: they bind a name, not a line of the file."""
    alts = []
    for alt in pattern.split("|"):
        try:
            alts.append([re.compile(p.replace("^", "").replace("$", ""), re.I | re.S) for p in re.split(r"(?<!\\)\.(?![*+?{])", alt) if p])
        except re.error:
            return None
    return lambda text: any(all(r.search(text) for r in parts) for parts in alts)


def cmd_show(a, root):
    """Run `show`: print the outline, at --depth or at the deepest depth that fits --budget; with --match, only the matching lines."""
    global ONLY
    if a.depth is not None and a.depth < 1:
        fail(f"--depth {a.depth} is not valid: it counts kinds of thing below PATH, from 1 (folders) to 4 (members). Try `codemap show --depth 2`.")
    if a.budget is not None and a.budget < 1:
        fail(f"--budget {a.budget} is not valid: give the number of tokens the outline may use, for example `codemap show --budget 5000`.")
    check_path(root, a.path)
    if a.path and "::" not in a.path and os.path.isdir(os.path.join(root, a.path)) and not has_code(os.path.join(root, a.path)):
        print(f"note: there is no code under {a.path} that codemap maps (no file with a parser extension, or all of it is ignored): `codemap parsers` lists the extensions", file=sys.stderr)
    if a.since:
        STALE.update(stale_ids(root, a.since))
    if a.match:
        try:
            rx = re.compile(a.match, re.I)
        except re.error as e:
            sys.exit(f"codemap: not a regular expression: {a.match} ({e})")
        maybe = file_filter(a.match)
        def can_match(rel):   # parse only the files that can hold a match
            if maybe is None or rx.search(rel):
                return True
            try:
                return maybe(open(os.path.join(root, rel), encoding="utf-8", errors="replace").read())
            except OSError:
                return False
        ONLY = can_match
    if a.budget is not None:
        out, note = fit(root, a.path, a.budget, a.private)
        if note:
            print("note: " + note, file=sys.stderr)
    else:
        out = render(root, a.path, a.depth or (4 if a.match else 1), a.private)
    if a.match:
        out = match_lines(out, a.match)
        if not out:
            print(f"no line of the outline matches {a.match}" + (f" under {a.path}" if a.path else "") + ". Try fewer or broader words (`--match 'word|synonym'`), or drop the PATH to search the whole repo.")
            sys.exit(1)
        lines = out.splitlines()
        if len(lines) > MATCH_MAX:
            out = "\n".join(lines[:MATCH_MAX])
            print(f"note: {len(lines) - MATCH_MAX} more line(s) not shown: narrow the pattern or give a PATH", file=sys.stderr)
    print(out)


def cmd_get(a, root):
    """Run `get`: print the signature and doc comment of each id, or its source lines with --body."""
    missing = []
    for sid in a.ids:
        if "::" not in sid and not sid.endswith("/") and os.path.isdir(os.path.join(root, sid)):
            sid += "/"   # a folder
        if sid.endswith("/") and os.path.isdir(os.path.join(root, sid)):
            print(f"== {sid}  folder")
            print(dir_desc(root, sid.rstrip("/"))[0] or "(no description)")
            continue
        s = find_symbol(root, sid) if "::" in sid else None
        if s is None:
            p = parse(os.path.join(root, sid), sid) if is_code(sid) and os.path.isfile(os.path.join(root, sid)) else None
            print(f"== {sid}" + (f"  ({p['lines']} lines)" if p else "  NOT FOUND"))
            if not p:
                missing.append(sid)
                print("   " + (f"`{sid}` is a file, but not code that codemap maps (no parser for its extension): `codemap parsers` lists the extensions." if "::" not in sid and os.path.isfile(os.path.join(root, sid)) else f"module `{sid.partition('::')[0]}` has no symbol `{sid.partition('::')[2]}`: `codemap show {sid.partition('::')[0]} --depth 3` lists its symbols." if "::" in sid and os.path.isfile(os.path.join(root, sid.partition("::")[0])) else "not an id of this repo. " + not_found_hint(root, sid)))
            if p and not a.body:
                print(p["doc"] or "(no doc comment)")
            elif p:
                print(open(os.path.join(root, sid), encoding="utf-8", errors="replace").read().rstrip("\n"))
            continue
        print(f"== {s['id']}  {s['kind']}  L{s['line']}-{s['end']}")
        if a.body:   # the source lines of the symbol, as they are in the file
            lines = open(os.path.join(root, sid.partition("::")[0]), encoding="utf-8", errors="replace").read().splitlines()
            print("\n".join(lines[s["line"] - 1:s["end"]]))
        else:
            print(s["sig"])
            print(s["doc"] or "(no doc comment)")
    if missing:
        sys.exit(1)


# ---------------------------------------------------------------- check
def touched(p, rel, ranges):
    """Yield (symbol, lines) for the symbols of a parsed file that need a doc comment and, with ranges, that the change touched."""
    hit = (lambda lo, hi: True) if ranges is None else (lambda lo, hi: any(x <= hi and y >= lo for x, y in ranges[rel]))
    for s in walk_syms(p["syms"]):
        if not visible(s, False) or not any(hit(lo, hi) for lo, hi in own_ranges(s)) or s["exempt"]:
            continue
        n = s["end"] - s["line"] + 1
        if s["kind"] == "class" or (n >= MIN_LINES and not s["optional"]):
            yield s, n


def is_stale(s, old):
    """True when the code of a symbol changed since the old version and its doc comment did not."""
    return bool(s["doc"] and old and s["id"] in old and old[s["id"]]["hash"] != s["hash"] and old[s["id"]]["doc"] == s["doc"])


def stale_ids(root, ref):
    """Return the ids of the symbols whose code changed since ref and whose doc comment did not (none when git cannot diff)."""
    ranges = changed_ranges(root, ref)
    if ranges is None:
        print(f"note: git cannot diff against {ref} here (not a git repository, or unknown ref): no `~` marks", file=sys.stderr)
        return set()
    ids = set()
    for rel in ranges:
        if not os.path.isfile(os.path.join(root, rel)):
            continue
        p = parse(os.path.join(root, rel), rel)
        if p is None or skip_describe(root, rel):
            continue
        old = old_symbols(root, rel, ref)
        ids.update(s["id"] for s, n in touched(p, rel, ranges) if is_stale(s, old))
    return ids


def old_symbols(root, rel, ref):
    """Return {id: symbol} of a file as it is at the git ref: {} if the file is new there, None when git cannot tell."""
    run = git(root, "show", f"{ref}:{rel}")
    if run.returncode != 0:
        return {} if "exists on disk, but not in" in run.stderr or "does not exist" in run.stderr else None
    m = parser_for(rel)
    p = run_parser(m, run.stdout, rel) if m else None
    return {s["id"]: s for s in walk_syms(p["syms"])} if p else None


def cmd_check(a, root):
    """Run `check`: list the public symbols with no doc comment, and with --since the ones whose code changed but whose doc comment did not."""
    check_path(root, a.path)
    issues = []
    ranges = changed_ranges(root, a.since) if a.since else None
    if a.since and ranges is None:
        print(f"note: git cannot diff against {a.since} here (not a git repository, or unknown ref): checking every symbol", file=sys.stderr)
    files = ([f for f in ranges if os.path.isfile(os.path.join(root, f)) and walked(root, f, a.path)]
             if ranges is not None else list(walk_files(root, a.path)))
    hit = (lambda rel, lo, hi: True) if ranges is None else (lambda rel, lo, hi: any(x <= hi and y >= lo for x, y in ranges[rel]))
    unparsed = []
    for rel in files:
        p = parse(os.path.join(root, rel), rel)
        if p is None:   # a file that does not parse must not pass in silence
            unparsed.append(rel)
            continue
        if skip_describe(root, rel):
            continue
        old = old_symbols(root, rel, a.since) if ranges is not None else None
        if hit(rel, 1, p["lines"]) and p["lines"] >= 10 and not p["doc"] and not is_folder_file(rel, p):
            issues.append((rel, "module without a doc comment"))
        for s, n in touched(p, rel, ranges):
            if not s["doc"]:
                issues.append((s["id"], f"no doc comment ({n} lines)"))
            elif is_stale(s, old):
                issues.append((s["id"], f"the code changed since {a.since} and the doc comment did not: is its first line still true? ({n} lines)"))
    if ranges is None and not files:
        print(f"note: no code under {a.path or 'the repo'} that codemap maps, so nothing was checked (no file with a parser extension, or all of it is ignored): `codemap parsers` lists the extensions", file=sys.stderr)
    for i, why in issues:
        print(f"{i}: {why}")
    print(f"{len(issues)} issue(s) in {len(files)} file(s)")
    if unparsed:
        print(f"note: {len(unparsed)} file(s) do not parse and were not checked: {', '.join(unparsed[:5])}{' ...' if len(unparsed) > 5 else ''}", file=sys.stderr)
    missing = no_parser(root, a.path, a.since if ranges is not None else None)
    if missing:
        what = ", ".join(f"{n} {e}" for e, n in sorted(missing.items()))
        print(f"note: no code map parser for {what} file(s), so they were not checked: install the plugin that ships one, or, if the user agrees, run `codemap ignore {' '.join(sorted(missing))}`", file=sys.stderr)
    sys.exit(1 if issues else 0)



def cmd_parsers(a, root):
    """Run `parsers`: print the parser of each extension, where it was found, and the ignored ones."""
    for exts, name, path, used in FOUND:
        hidden = [e for e in exts if e not in used]
        print(f"{' '.join(exts)}  {name}  {path}" + (f"  (hidden by a closer parser: {' '.join(hidden)})" if hidden else ""))
    if not FOUND:
        print("no parser found")
    if IGNORED:
        print(f"ignored in this repo: {' '.join(sorted(IGNORED))}")



class Parser(argparse.ArgumentParser):
    """An argument parser whose errors say what to do next."""

    def error(self, message):
        if "unrecognized arguments" in message:
            message += " (give the options of a command after the command, for example `codemap show --depth 2`)"
        sys.stderr.write(f"codemap: {message}\n{self.format_usage()}"
                         f"Run `{self.prog} --help` for the options. To look around the repo, start with `codemap show --budget 5000`.\n")
        sys.exit(2)


def main():
    """Parse the command line, load the parsers and the git scope, then run the command."""
    ap = Parser(prog="codemap", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=".", help="repo root (default: current directory)")
    sub = ap.add_subparsers(dest="cmd", metavar="{show,get,check,parsers,ignore}")
    s = sub.add_parser("show"); s.add_argument("path", nargs="?", default=""); s.add_argument("--match", help="keep only the outline lines that match this regex, with the lines above them; with no --depth, search at the deepest depth"); s.add_argument("--depth", type=int, help="kinds of thing below PATH (default 1): folder > module > symbol > member"); s.add_argument("--private", action="store_true"); s.add_argument("--budget", type=int, help="pick the deepest --depth whose outline fits in about this many tokens"); s.add_argument("--since", help="put a ~ before the description of the symbols whose code changed since this git ref and whose doc comment did not"); s.set_defaults(f=cmd_show)
    g = sub.add_parser("get"); g.add_argument("ids", nargs="+", help="one or more ids: ask for every symbol you need in one call"); g.add_argument("--body", action="store_true", help="print the source lines of each symbol instead of its doc comment"); g.set_defaults(f=cmd_get)
    c = sub.add_parser("check"); c.add_argument("path", nargs="?", default=""); c.add_argument("--since", help="only symbols touched since this git ref"); c.set_defaults(f=cmd_check)
    ps = sub.add_parser("parsers"); ps.set_defaults(f=cmd_parsers)
    ig = sub.add_parser("ignore"); ig.add_argument("exts", nargs="+"); ig.add_argument("--remove", action="store_true", help="map these extensions again"); ig.set_defaults(f=cmd_ignore)
    a = ap.parse_args()
    for stream in (sys.stdout, sys.stderr):   # descriptions can hold any character: do not stop on a console that is not UTF-8
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if a.cmd is None:
        ap.error("give a command: show, get, check, parsers or ignore")
    if not os.path.isdir(a.root):
        fail(f"--root `{a.root}` is not a folder. Run codemap inside the repo, or pass the repo folder with --root.")
    load_parsers()
    if not PARSERS and a.cmd not in ("parsers", "ignore"):   # with no parser, every command would show an empty, clean repo
        sys.exit("codemap: no code map parser found next to this skill: install the plugin of a language, such as python-dev (`codemap parsers` lists where it looked)")
    root = os.path.abspath(a.root); load_repo(root)
    if a.cmd != "ignore":   # `ignore` must still run to remove a line that clashes with a parser
        load_ignored(root)
    else:
        IGNORED.update(l[1:] for l in ignore_lines(root) if l.startswith("*."))
    if hasattr(a, "path"):
        a.path = a.path.rstrip("/")
    try:
        a.f(a, root)
        sys.stdout.flush()
    except BrokenPipeError:   # the reader stopped early (| head): end quietly, as other tools do
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        sys.exit(141)
    except (OSError, UnicodeError, re.error, subprocess.SubprocessError) as e:
        if os.environ.get("CODEMAP_DEBUG"):
            raise
        fail(f"{type(e).__name__}: {e}. The command could not finish: check that the paths it names exist and can be read or written, then run it again (CODEMAP_DEBUG=1 prints the traceback).")
    except ParserError as e:
        fail(f"{e}. This is a bug in the parser, not in the file: report it with the traceback that CODEMAP_DEBUG=1 prints.")
    except Exception as e:   # a bug in the engine: still say what failed and how to see more
        if os.environ.get("CODEMAP_DEBUG"):
            raise
        fail(f"internal error in `{a.cmd}` ({type(e).__name__}: {e}). This is a bug in codemap: report it with the traceback that CODEMAP_DEBUG=1 prints.")


if __name__ == "__main__":
    main()
