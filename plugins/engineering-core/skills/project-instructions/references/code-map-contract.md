# Code map contract

A code map shows the structure of a codebase as a tree, with a one-line description on each node. One engine, `engineering-core:codemap`, runs the commands for every language. Each language plugin ships a parser for its files. The core skills then use the code map of any repo in the same way, and a repo with several languages has one tree.

## What a language plugin ships

The parser, in `assets/codemap_parser.py` of one skill of the plugin. Put it in the `<language>-conventions` skill (for example `python-dev:python-conventions`) when the plugin has one. That skill also says how to write doc comments in the language. Ship a separate skill only when the language needs more code map text than the conventions skill can hold. The engine finds the parser by its file name, in any skill folder. The `Code map` section of the project's `AGENTS.md` names `engineering-core:codemap`, not the parsers.

## The parser

The parser is a Python module that uses only the standard library. It defines:

- `EXTENSIONS`: the file extensions it reads, such as `(".py",)`. `NAME`: the name of the language.
- `parse(text, rel)`: for the text of the file at path `rel`, a dict `{"doc", "syms", "lines", "hash"}`, or `None` when the text does not parse. A symbol is a dict `{"id", "name", "kind", "sig", "line", "end", "doc", "hash", "children", "private", "exempt", "optional"}`:
  - `kind` is `"class"` for a type, and a member kind (`"function"`, `"method"`, `"signal"`, ...) for the rest.
  - `doc` is the doc comment as plain text, or `None`.
  - `private` hides the symbol unless `--private` is given. `exempt` means that `check` and `todo` never ask for a description. `optional` means that `check` asks for a description only when the symbol is a class.
  - Optional: `transparent` marks a group in the tree that is not part of the ids, such as a banner section of a script. Its children keep the ids of top-level symbols (`app.js::render`, not `app.js::state.render`), and the engine finds them through the group.
  - `show` counts the members of a module by kind: classes, functions (with methods), then each other kind.
- Optional: `SKIP_DIRS` (folder names that never hold code of the project), `SKIP_DIR_SUFFIXES`, `FOLDER_FILE` (a file whose doc comment describes its folder, such as `__init__.py`), and `skip_file(name)` (files that need no description, such as tests).

## Where the engine finds the parsers

The engine looks only in the skill folders where it is installed, closest first:

1. The skills folder that holds `codemap`: the `.agents/skills` links of the installer, or the skills a project copies.
2. When that folder belongs to a plugin: the other plugins next to it. This is `plugins/<p>/skills` in a marketplace checkout, and the highest version of `<marketplace>/<p>/<version>/skills` in a plugin cache.

The engine never searches the tree that `--root` names. For each extension, the closest parser wins. `codemap parsers` lists each parser, its path, and the extensions that a closer parser hid.

## The tree and the ids

The tree is folder, module (file), type, member. An id is the path of the file, then `::`, then the dotted name of the symbol (`pkg/mod.py::Class.method`). The id of a module is its path. The id of a folder is its path with a `/` at the end. The engine owns folders: a folder that holds files of several languages has one node and one description.

## Commands

- `show [PATH] [--depth N] [--budget T]`: the outline of a folder, a module or a symbol, N levels below PATH. `--budget` picks the deepest outline that fits in about T tokens, and says on stderr when even depth 1 does not fit. A `~` before a description marks it as stale.
- `get ID [ID ...] [--summary] [--doc] [--body]`: the one-liner, the signature with the doc comment, and the source lines of each symbol. With no option, the one-liner and the doc comment; with options, only the parts named.
- `find NAME [PATH]`: the ID, line range and description of each symbol named NAME or `Class.member`, private ones included. It parses only the files that hold the name, names on stderr those that do not parse, and exits 1 when nothing matches. There is no callers command: calls can be dynamic, so such a list would look complete when it is not.
- `check [PATH] [--since REF]`: the symbols with no one-liner or a stale one. A function of fewer than 3 lines needs no description. One line per symbol (`ID: reason`), then `N issue(s) in M file(s)`. The exit status is 1 when there are issues. With `--since REF`, only the symbols whose lines changed since that git ref. The length of a doc comment is never checked.
- `set ID "one-liner" [ID "one-liner" ...]`: store a description.
- `todo`, `stale`, `prune`: what still needs a description, the stale descriptions, and the removal of the ones whose code is gone.
- `parsers`: the parsers found, and the extensions the repo ignores.
- `ignore EXT [EXT ...] [--remove]`: stop or start mapping the files with these extensions in this repo.

## Descriptions

The one-liner of a symbol is a summary of up to 100 characters, written by the agent and independent of the doc comment. It comes from `.codemap.jsonl` at the repo root, and where there is none, the first sentence of the doc comment is the one-liner when it fits 100 characters. The map is filled in full before it is used: `check` lists what has no one-liner. The file has one JSON line per id, `{"id", "hash", "summary"}`, sorted by id, so that it merges cleanly. The project commits it with the code.

The hash says what the summary described. The parser defines it for symbols and modules, as the code of a function without its doc comment, so editing a doc comment never makes a summary stale. The hash of a folder is the names of its modules and of its folders that hold code. A summary is stale when its hash no longer matches.

`stale` and `prune` judge only the ids of the extensions that have a parser. The lines of other languages stay as they are.

## What the repo ignores

`.codemapignore` at the repo root holds one entry per line, and `#` starts a comment. The project commits it with `.codemap.jsonl`.

- A path prefix (`vendor/`, `pkg/generated`): the code there needs no one-liner. `check` and `todo` skip it. `show` still lists it.
- `*.EXT` (`*.cpp`): code with this extension that the repo does not map, such as native code. `check` writes no note about it. An extension that a parser reads cannot be ignored: `ignore` refuses it, and with such a line in the file every command fails until the line is removed. To skip code that a parser reads, list its paths instead.

`ignore EXT ...` adds `*.EXT` lines, and `ignore --remove EXT ...` removes them.

## A check must not look clean when it could not look

- If it cannot make the git diff (no git repository, unknown ref), it says so on stderr and checks every symbol.
- If a file does not parse, it names the file on stderr.
- If code files have no parser, it counts them by extension on stderr, unless `.codemapignore` ignores the extension.
- With no parser at all, every command except `parsers` fails.
- It never prints "0 issues" for code that it did not read. Code with an ignored extension is not code it could read.

Without this rule, a final check can pass on every run and find nothing.

## Languages without a parser

Until a plugin ships a parser for the language, the `Code map` section of `AGENTS.md` holds a manual repo map for that language's code: every directory and key file with one line on its role. The agent updates it in its own final commit when the work adds, moves, renames or removes a key path or module. A repo where some languages have a parser names `engineering-core:codemap`, and keeps the manual map only for the rest.
