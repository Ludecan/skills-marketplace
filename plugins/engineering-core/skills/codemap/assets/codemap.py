#!/usr/bin/env python3
"""codemap: a live outline of a codebase, for every language that has a code map parser. Stdlib only.

  codemap.py show  [PATH] [--depth N | --budget TOKENS] [--private]   outline of a folder, a module or one symbol
  codemap.py get   ID [ID ...]                      full signature and doc comment of each id
  codemap.py check [PATH] [--since REF]             missing or too long descriptions
  codemap.py todo  [PATH] [--all]                   folders, modules and classes that still need a one-liner
  codemap.py set   ID "one-liner" [ID "one-liner" ...]   store one-liners (or --json FILE, `-` for stdin)
  codemap.py stale [PATH]                           stored one-liners whose code changed, or whose code is gone
  codemap.py prune                                  remove the stored one-liners whose code is gone
  codemap.py parsers                                the parser of each file extension, and where it was found
  codemap.py ignore EXT [EXT ...] [--remove]        do not map the files with these extensions in this repo

A PATH is a folder (`pkg/sub`), a module (`pkg/mod.py`) or a symbol id (`pkg/mod.py::Class.method`).
The tree is folder > module > class > member; `--depth N` expands N levels below PATH.

Each language plugin ships a parser, `assets/codemap_parser.py` in one of its skills (usually
`<language>-conventions`). The engine loads the parsers of the skill folders next to its own, and never
from the repo it maps.

The one-liner of a thing is the first sentence of its doc comment (a folder uses the doc comment of its
folder file, such as `__init__.py`). Where there is none, the one-liner comes from the file
`.codemap.jsonl` at the repo root: one JSON line per id, `{"id", "hash", "summary"}`, sorted by id, so
it merges cleanly. The hash says what the one-liner described (the parser defines it; a folder hashes the
names of its modules and folders), and the one-liner is stale when it changes. A stale one-liner is shown
with a `~` in front of it.

The file `.codemapignore` at the repo root lists path prefixes that need no one-liner, one per line, and
`*.EXT` lines for the code extensions the repo does not map (for example native code). An ignored
extension must have no parser here: then the repo would ignore code that the tool can read.
"""
import argparse, hashlib, importlib.util, json, os, re, subprocess, sys

BASE_SKIP_DIRS = {"node_modules", "build", "dist"}
INDEX_FILE = ".codemap.jsonl"
IGNORE_FILE = ".codemapignore"
PARSER_FILE = "codemap_parser.py"
SUMMARY_MAX = 100       # characters of a one-liner before `check` flags it
DOC_MAX_LINES = 25      # lines of a doc comment before `check` flags it
MIN_LINES = 3           # a function shorter than this does not need a description
INDEX = {}              # id -> {"id", "hash", "summary"}, loaded from INDEX_FILE
PARSERS = {}            # extension -> parser module
IGNORED = set()         # extensions this repo does not map: the `*.EXT` lines of IGNORE_FILE
FOUND = []              # (extensions, name, path, extensions it serves) of every parser file found
SKIP_DIRS = set(BASE_SKIP_DIRS)
SKIP_DIR_SUFFIXES = ()
# Source extensions that are code: a file with one of them and no parser is named by `check`.
CODE_EXTENSIONS = (".py", ".gd", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".kt",
                   ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".rb", ".php", ".swift", ".lua", ".scala")


def _h(text):
    return hashlib.sha1(text.encode()).hexdigest()[:10]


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
            spec.loader.exec_module(mod)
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


def load_repo(root):
    """Read the files that git tracks, or would track (untracked and not ignored).

    Ignored files, the contents of submodules and nested repositories are then not part of the map.
    Outside a git repository, every file counts.
    """
    REPO["root"] = root
    run = subprocess.run(["git", "-C", root, "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                         capture_output=True, text=True)
    if run.returncode != 0:
        return
    files = {f for f in run.stdout.split("\0") if f and not f.endswith("/")}   # "dir/" is a nested repository
    dirs = {"."}
    for f in files:
        d = os.path.dirname(f)
        while d and d not in dirs:
            dirs.add(d); d = os.path.dirname(d)
    REPO["files"], REPO["dirs"] = files, dirs


def in_repo(path, is_dir):
    """True when git counts this absolute path as part of the repo (always, outside git)."""
    if REPO["files"] is None:
        return True
    rel = os.path.relpath(path, REPO["root"])
    return rel in (REPO["dirs"] if is_dir else REPO["files"])


def _skip_dir(d, suffixes=True):
    return d.startswith(".") or d in SKIP_DIRS or (suffixes and d.endswith(SKIP_DIR_SUFFIXES))


# ---------------------------------------------------------------- parsing
_cache = {}


def parse(path, rel):
    """The parser's view of a file: {"doc", "syms", "lines", "hash"}, or None when it does not parse."""
    if path not in _cache:
        m = parser_for(path)
        _cache[path] = m.parse(open(path, encoding="utf-8", errors="replace").read(), rel) if m else None
    return _cache[path]


_UNDERLINE = re.compile(r"^[=\-~^\"#*+_.:]{3,}$")


def one_liner(doc, n=SUMMARY_MAX):
    """First sentence of a doc comment, wrapped lines joined, cut at n characters. A title with an underline is skipped."""
    if not doc:
        return ""
    paras = [p.strip() for p in doc.strip().split("\n\n") if p.strip()]
    while len(paras) > 1 and (paras[0].count("\n") <= 1 and _UNDERLINE.match(paras[0].splitlines()[-1].strip()) or _UNDERLINE.match(paras[0].strip())):
        paras.pop(0)
    para = " ".join(paras[0].split()) if paras else ""
    para = re.sub(r"^\S[^\n]*? [=\-~^#*+]{3,} ", "", para) if _UNDERLINE.match(para.split(" ")[-1] if " " in para else "") else para
    m = re.search(r"(?<=[a-z0-9\)])\.(\s|$)", para)
    first = para[: m.start() + 1] if m else para
    return first if len(first) <= n else first[: n - 1] + "…"


def visible(s, private):
    return private or not s["private"]


def describe(i, h, doc):
    """Return (text, state) of a symbol: its doc comment first, else a stored one-liner.

    (text, state): the doc comment first, then a fresh stored one-liner; state is doc, fresh, stale or none."""
    if doc:
        return one_liner(doc), "doc"
    e = INDEX.get(i)
    if e:
        return (e["summary"], "fresh") if e["hash"] == h else ("~ " + e["summary"], "stale")
    return "", "none"


def is_folder_file(rel, p):
    """A folder file with no symbols (an empty `__init__.py`) needs no one-liner of its own."""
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


def dir_hash(root, rel):
    """Return the hash of a folder's code subfolders and files, so a stored folder one-liner can go stale."""
    dirs, files = entries(os.path.join(root, rel))
    return _h("|".join([d + "/" for d in dirs if has_code(os.path.join(root, rel, d))] + files))


def dir_desc(root, rel):
    """Return (text, state) of a folder: its folder file's doc comment, else the stored one-liner."""
    doc = None
    for ff in sorted(folder_files()):
        init = os.path.join(root, rel, ff)
        if os.path.exists(init):
            doc = (parse(init, rel + "/" + ff) or {}).get("doc")
            break
    return describe(dir_id(rel), dir_hash(root, rel), doc)


def mod_desc(root, rel):
    """Return (text, state) of a module: its doc comment, else the stored one-liner."""
    p = parse(os.path.join(root, rel), rel)
    return describe(rel, p["hash"], p["doc"]) if p else ("", "none")


# ---------------------------------------------------------------- the tree
def show_dir(root, rel, depth, private, out, ind=0):
    """Append the outline lines of a folder to out, depth levels deep."""
    dirs, files = entries(os.path.join(root, rel) if rel else root)
    for d in dirs:
        r = f"{rel}/{d}" if rel else d
        if not has_code(os.path.join(root, r)):
            continue
        out.append(f"{'  ' * ind}{d}/  {dir_desc(root, r)[0]}".rstrip())
        if depth > 1:
            show_dir(root, r, depth - 1, private, out, ind + 1)
        else:
            nd, nf = entries(os.path.join(root, r))
            out[-1] += f"  [{len(nd)} folders, {len(nf)} modules]"
    for f in files:
        if f in folder_files() and rel:
            continue   # its doc comment is the folder's one-liner
        show_file(root, f"{rel}/{f}" if rel else f, depth, private, out, ind)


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
    out.append(f"{'  ' * ind}{mark}{s['sig']}  L{s['line']}-{s['end']}  {describe(s['id'], s['hash'], s['doc'])[0]}".rstrip())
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


def current_hash(root, i):
    """Hash of what id `i` describes now, or None when it is gone."""
    try:
        if "::" in i:
            s = find_symbol(root, i)
            return s["hash"] if s else None
        if i.endswith("/"):
            return dir_hash(root, i[:-1]) if os.path.isdir(os.path.join(root, i)) else None
        p = parse(os.path.join(root, i), i) if os.path.isfile(os.path.join(root, i)) else None
        return p["hash"] if p else None
    except OSError:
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
                yield os.path.relpath(os.path.join(dp, f), root)


def walked(root, rel, base=""):
    """True when walk_files(root, base) visits the file rel: the same skipped folders, git scope and PATH."""
    base = os.path.normpath(base) if base else ""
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
        rel = os.path.relpath(dp, root)
        if rel != "." and has_code(dp):
            yield rel


# ---------------------------------------------------------------- the stored one-liners
def load_index(root):
    """Read the stored one-liners of INDEX_FILE into INDEX."""
    INDEX.clear()
    path = os.path.join(root, INDEX_FILE)
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            if line.strip():
                j = json.loads(line); INDEX[j["id"]] = j


def save_index(root):
    """Write INDEX to INDEX_FILE, one sorted JSON line per id."""
    with open(os.path.join(root, INDEX_FILE), "w", encoding="utf-8") as f:
        for i in sorted(INDEX):
            f.write(json.dumps(INDEX[i], ensure_ascii=False, separators=(",", ":")) + "\n")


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
                 f"or list the paths that need no one-liner instead")


def cmd_ignore(a, root):
    """Run `ignore`: add or remove `*.EXT` lines in IGNORE_FILE; a parsed extension cannot be ignored."""
    exts = ["." + e.lstrip("*.") for e in a.exts]
    bad = [e for e in exts if not re.fullmatch(r"\.[A-Za-z0-9_+-]+", e)]
    if bad:
        sys.exit(f"not an extension: {', '.join(bad)} (write .cpp or cpp)")
    parsed = [e for e in exts if e in PARSERS]
    if parsed and not a.remove:
        sys.exit(f"a parser reads {' '.join(parsed)} files: they cannot be ignored. List the paths that need no one-liner in {IGNORE_FILE}")
    path = os.path.join(root, IGNORE_FILE)
    lines = open(path, encoding="utf-8").read().splitlines() if os.path.exists(path) else []
    if a.remove:
        lines = [l for l in lines if l.strip() not in {"*" + e for e in exts}]
    else:
        lines += ["*" + e for e in exts if e not in IGNORED]
    open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n" if lines else "")
    load_ignored(root)
    print(f"ignored in this repo: {' '.join(sorted(IGNORED)) or '(none)'}")


def cmd_set(a, root):
    """Run `set`: store a one-liner for each ID with the hash of its current code."""
    pairs = {}
    if a.json:
        pairs.update(json.load(sys.stdin if a.json == "-" else open(a.json)))
    if len(a.items) % 2:
        sys.exit("set needs pairs: ID \"one-liner\"")
    pairs.update(dict(zip(a.items[::2], a.items[1::2])))
    bad = []
    for i, text in pairs.items():
        text = " ".join(str(text).split())
        h = current_hash(root, i)
        if h is None:
            bad.append(f"{i}: not found"); continue
        if not text or len(text) > SUMMARY_MAX:
            bad.append(f"{i}: the one-liner must be 1-{SUMMARY_MAX} characters, it has {len(text)}"); continue
        INDEX[i] = {"id": i, "hash": h, "summary": text}
    save_index(root)
    print(f"stored {len(pairs) - len(bad)} of {len(pairs)} one-liner(s)")
    for b in bad:
        print("  skipped " + b)
    sys.exit(1 if bad else 0)


def owned(i):
    """An id that the loaded parsers can judge. A one-liner of a language with no parser here is kept as it is."""
    return i.endswith("/") or is_code(i.partition("::")[0])


def cmd_stale(a, root):
    """Run `stale`: list the stored one-liners whose code changed or is gone."""
    n = 0
    for i in sorted(INDEX):
        if a.path and not i.startswith(a.path) or not owned(i):
            continue
        h = current_hash(root, i)
        if h is None:
            print(f"{i}: GONE  (was: {INDEX[i]['summary']})"); n += 1
        elif h != INDEX[i]["hash"]:
            print(f"{i}: CHANGED  (was: {INDEX[i]['summary']})"); n += 1
    print(f"{n} stale one-liner(s)")
    sys.exit(1 if n else 0)


def cmd_prune(a, root):
    """Run `prune`: remove the stored one-liners whose code is gone."""
    gone = [i for i in INDEX if owned(i) and current_hash(root, i) is None]
    for i in gone:
        del INDEX[i]
    save_index(root); print(f"removed {len(gone)} one-liner(s) whose code is gone")


DESCRIBE_SKIP = {"tests", "test", "testing", "examples", "docs", "doc", "benchmarks", "asv_bench", "scripts", "extern", "_vendor", "vendored", "packages"}


def skip_describe(root, rel):
    """Test, doc and vendored paths need no one-liners. A `.codemapignore` file lists more path prefixes."""
    parts = rel.split("/")
    m = parser_for(parts[-1])
    if any(x in DESCRIBE_SKIP for x in parts[:-1]) or (m and hasattr(m, "skip_file") and m.skip_file(parts[-1])):
        return True
    return any(rel.startswith(l) for l in ignore_lines(root) if not l.startswith("*."))


def needs(root, base="", every=False):
    """Yield (id, kind, what) for each folder, module and class that has no one-liner yet.

    Yield (id, kind, what) for folders, modules and classes (every symbol with `every`) that have no one-liner yet."""
    for rel in walk_dirs(root, base):
        if skip_describe(root, rel + "/x"):
            continue
        if dir_desc(root, rel)[1] in ("none", "stale"):
            dirs, files = entries(os.path.join(root, rel))
            yield dir_id(rel), "folder", f"{len(dirs)} folders, {len(files)} modules: " + ", ".join((dirs + files)[:8])
    for rel in walk_files(root, base):
        if skip_describe(root, rel):
            continue
        p = parse(os.path.join(root, rel), rel)
        if p is None:
            continue
        if mod_desc(root, rel)[1] in ("none", "stale") and not is_folder_file(rel, p) and p["lines"] >= 10:
            yield rel, "module", f"{p['lines']} lines: " + ", ".join(s["name"] for s in p["syms"][:8])
        for s in walk_syms(p["syms"]):
            if not visible(s, False) or s["exempt"]:
                continue
            big = s["kind"] == "class" or every
            if big and describe(s["id"], s["hash"], s["doc"])[1] in ("none", "stale") and (s["end"] - s["line"] + 1 >= MIN_LINES):
                yield s["id"], s["kind"], s["sig"]


def cmd_todo(a, root):
    """Run `todo`: list what still needs a one-liner, folders, modules and classes first."""
    n = 0
    for i, kind, what in needs(root, a.path, a.all):
        print(f"{i}\t{kind}\t{what}"); n += 1
    print(f"{n} to describe")


# ---------------------------------------------------------------- show, get, check
def render(root, path, depth, private):
    """Return the outline lines of a folder, a module or a symbol, depth levels below it."""
    out = []
    if "::" in path:   # the line of the symbol itself, then depth levels of members
        s = find_symbol(root, path)
        if not s:
            sys.exit(f"not found: {path}")
        show_sym(s, depth + 1, private, out, 0)
    elif path and os.path.isfile(os.path.join(root, path)):
        show_file(root, path, depth + 1, private, out)
    else:
        show_dir(root, path, depth, private, out)
    return "\n".join(out)


def cmd_show(a, root):
    """Run `show`: print the outline, at --depth or at the deepest depth that fits --budget."""
    if a.budget:   # the deepest outline that fits in about `budget` tokens (4 characters each); at least depth 1
        best, last = render(root, a.path, 1, a.private), 0
        if len(best) / 4 > a.budget:   # even depth 1 does not fit: say so, so a long outline does not look intended
            print(f"note: the outline of {a.path or '.'} is about {len(best) // 4} tokens at depth 1, over --budget "
                  f"{a.budget}: filter it (| grep WORD) or show a narrower path", file=sys.stderr)
        for d in range(2, 9):
            text = render(root, a.path, d, a.private)
            if len(text) / 4 > a.budget or len(text) == last:
                break
            best, last = text, len(text)
        print(best)
    else:
        print(render(root, a.path, a.depth, a.private))


def cmd_get(a, root):
    """Run `get`: print the signature and doc comment of each symbol."""
    for sid in a.ids:
        s = find_symbol(root, sid) if "::" in sid else None
        if s is None:
            p = parse(os.path.join(root, sid), sid) if is_code(sid) and os.path.isfile(os.path.join(root, sid)) else None
            print(f"== {sid}" + (f"  ({p['lines']} lines)" if p else "  NOT FOUND"))
            if p:
                print(p["doc"] or mod_desc(root, sid)[0] or "(no description)")
            continue
        print(f"== {s['id']}  {s['kind']}  L{s['line']}-{s['end']}")
        if a.body:   # the source lines of the symbol, as they are in the file
            path = os.path.join(root, sid.partition("::")[0])
            lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
            print("\n".join(lines[s["line"] - 1:s["end"]]))
            continue
        print(s["sig"])
        print(s["doc"] or describe(s["id"], s["hash"], None)[0] or "(no description)")


def cmd_find(a, root):
    """Run `find`: list each symbol named NAME (or Class.member), with its id, line range and description."""
    last = a.name.rsplit(".", 1)[-1]
    hits, unparsed = [], []
    for rel in walk_files(root, a.path):
        try:
            if last not in open(os.path.join(root, rel), encoding="utf-8", errors="replace").read():
                continue   # only the files that hold the name are parsed
        except OSError:
            continue
        p = parse(os.path.join(root, rel), rel)
        if p is None:
            unparsed.append(rel)
            continue
        for sym in walk_syms(p["syms"]):
            qual = sym["id"].partition("::")[2]
            if not sym.get("transparent") and (sym["name"] == a.name or qual == a.name or qual.endswith("." + a.name)):
                hits.append(sym)
    for sym in hits:
        print(f"{sym['id']}  {sym['kind']}  L{sym['line']}-{sym['end']}  {describe(sym['id'], sym['hash'], sym['doc'])[0]}".rstrip())
    if unparsed:
        print(f"note: {len(unparsed)} file(s) that hold the name do not parse and were not searched: {', '.join(unparsed[:10])}", file=sys.stderr)
    if not hits:
        print(f"no symbol named {a.name}")
        sys.exit(1)


def _pathspecs(exts):
    return ["*" + e for e in sorted(exts)]


def changed_ranges(root, ref):
    """Return {file: [(first, last) line]} of the changes since ref, or None if git cannot diff."""
    run = subprocess.run(["git", "-C", root, "diff", "-U0", ref, "--", *_pathspecs(PARSERS)], capture_output=True, text=True)
    if run.returncode != 0:   # not a git repository, or an unknown ref: a silent empty diff would look like "0 issues"
        return None
    out = run.stdout
    ranges, cur = {}, None
    for l in out.splitlines():
        if l.startswith("+++ b/"):
            cur = l[6:]; ranges[cur] = []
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
        run = subprocess.run(["git", "-C", root, "diff", "--name-only", ref, "--", *_pathspecs(CODE_EXTENSIONS)], capture_output=True, text=True)
        files = [f for f in run.stdout.splitlines() if want(f) and walked(root, f, path)] if run.returncode == 0 else []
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


def docs_at(root, rel, ref):
    """Return {id: doc comment} of the symbols of a file as it was at ref ({} when the file is new or does not parse)."""
    run = subprocess.run(["git", "-C", root, "show", f"{ref}:{rel}"], capture_output=True, text=True)
    m = parser_for(rel)
    old = m.parse(run.stdout, rel) if run.returncode == 0 and m else None
    return {s["id"]: s["doc"] for s in walk_syms(old["syms"])} if old else {}


def cmd_check(a, root):
    """Run `check`: list the symbols with no description, a stale one, or one that is too long."""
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
        if hit(rel, 1, p["lines"]):
            if p["lines"] >= 10 and mod_desc(root, rel)[1] in ("none", "stale") and not is_folder_file(rel, p):
                issues.append((rel, "module without a one-liner"))
        doc_name = getattr(parser_for(rel), "DOC_NAME", "doc comment")
        before = docs_at(root, rel, a.since) if ranges is not None else None   # with --since, a long doc comment that already existed is not the change's fault
        for s in walk_syms(p["syms"]):
            if not visible(s, False) or not any(hit(rel, lo, hi) for lo, hi in own_ranges(s)) or s["exempt"]:
                continue
            n = s["end"] - s["line"] + 1
            state = describe(s["id"], s["hash"], s["doc"])[1]
            if state in ("none", "stale") and (s["kind"] == "class" or (n >= MIN_LINES and not s["optional"])):
                issues.append((s["id"], ("no one-liner" if state == "none" else "stale one-liner") + f" ({n} lines)"))
            if s["doc"]:
                was = (before or {}).get(s["id"])   # the doc comment at the ref: flag a length only when this change made it longer than it was
                first = one_liner(s["doc"], 10**6); nlines = len(s["doc"].splitlines())
                if len(first) > SUMMARY_MAX and len(first) > len(one_liner(was, 10**6) if was else 0):
                    issues.append((s["id"], f"first sentence is {len(first)} characters (max {SUMMARY_MAX})"))
                if nlines > DOC_MAX_LINES and nlines > (len(was.splitlines()) if was else 0):
                    issues.append((s["id"], f"{doc_name} is {nlines} lines (max {DOC_MAX_LINES})"))
    if ranges is None:
        for rel in walk_dirs(root, a.path):
            if not skip_describe(root, rel + "/x") and dir_desc(root, rel)[1] in ("none", "stale"):
                issues.append((dir_id(rel), "folder without a one-liner"))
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


def main():
    """Parse the command line, load the parsers, the index and the git scope, then run the command."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=".", help="repo root (default: current directory)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("show"); s.add_argument("path", nargs="?", default=""); s.add_argument("--depth", type=int, default=1, help="levels below PATH (default 1)"); s.add_argument("--private", action="store_true"); s.add_argument("--budget", type=int, help="pick the deepest --depth whose outline fits in about this many tokens"); s.set_defaults(f=cmd_show)
    g = sub.add_parser("get"); g.add_argument("ids", nargs="+"); g.add_argument("--body", action="store_true", help="print the source lines of each symbol"); g.set_defaults(f=cmd_get)
    fd = sub.add_parser("find"); fd.add_argument("name", help="a symbol name, or Class.member"); fd.add_argument("path", nargs="?", default=""); fd.set_defaults(f=cmd_find)
    c = sub.add_parser("check"); c.add_argument("path", nargs="?", default=""); c.add_argument("--since", help="only symbols touched since this git ref"); c.set_defaults(f=cmd_check)
    t = sub.add_parser("todo"); t.add_argument("path", nargs="?", default=""); t.add_argument("--all", action="store_true", help="also functions and methods"); t.set_defaults(f=cmd_todo)
    e = sub.add_parser("set"); e.add_argument("items", nargs="*"); e.add_argument("--json", help="file with an {id: one-liner} object; - for stdin"); e.set_defaults(f=cmd_set)
    st = sub.add_parser("stale"); st.add_argument("path", nargs="?", default=""); st.set_defaults(f=cmd_stale)
    pr = sub.add_parser("prune"); pr.set_defaults(f=cmd_prune)
    ps = sub.add_parser("parsers"); ps.set_defaults(f=cmd_parsers)
    ig = sub.add_parser("ignore"); ig.add_argument("exts", nargs="+"); ig.add_argument("--remove", action="store_true", help="map these extensions again"); ig.set_defaults(f=cmd_ignore)
    a = ap.parse_args()
    load_parsers()
    if not PARSERS and a.cmd not in ("parsers", "ignore"):   # with no parser, every command would show an empty, clean repo
        sys.exit("codemap: no code map parser found next to this skill: install the plugin of a language, such as python-dev (`codemap parsers` lists where it looked)")
    root = os.path.abspath(a.root); load_index(root); load_repo(root)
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


if __name__ == "__main__":
    main()
