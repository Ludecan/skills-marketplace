---
name: codemap
description: The code map of a repo, a live outline with a one-line description of every folder, module, class and function, in every language that has a code map parser. Use it to see what exists and where it lives before you search or read files, and after a change to check the symbols you touched.
---

# Code map

This skill is the tool of the `Code map` section of `AGENTS.md`. The code map contract (`references/code-map-contract.md` in the `project-instructions` skill) defines the commands, the parsers and the files. The tool uses only the Python standard library.

Run it as `python3 <skill folder>/assets/codemap.py --root <repo root> <command>`. Below, `codemap` means this command.

Each language plugin ships a parser, usually in its conventions skill (for example `python-dev:python-conventions`). That skill also says how to write doc comments in the language. The tool loads the parsers of the skills installed next to it.

## Commands

- `codemap show [PATH] [--depth N] [--budget T]`: the outline of a folder (`pkg/sub`), a module (`pkg/mod.py`) or a symbol (`pkg/mod.py::Class`), N levels below PATH (default 1: what the folder holds, or the members of the module or symbol). With `--budget`, the deepest outline that fits in about T tokens. A `~` before a description means that the code changed after the description was written.
- `codemap get ID [ID ...] [--summary] [--doc] [--body]`: the one-liner, the signature with the doc comment, and the source lines of each symbol. With no option, the one-liner and the doc comment; with options, only the parts you name (all three for everything).
- `codemap find NAME [PATH]`: the ID, line range and description of each symbol named NAME (or `Class.member`), private ones included.
- `codemap check [PATH] [--since REF]`: the symbols with no one-liner or a stale one. With `--since REF`, only the symbols touched since that git ref.
- `codemap set ID "one-liner" [ID "one-liner" ...]`: store a description.
- `codemap todo`, `codemap stale`, `codemap prune`: what still needs a description, which stored descriptions are stale, and remove the ones whose code is gone.
- `codemap parsers`: the parser of each file extension, and where it was found.
- `codemap ignore EXT [EXT ...] [--remove]`: stop or start mapping the files with these extensions in this repo. It writes `*.EXT` lines to `.codemapignore`, which also lists the paths that need no one-liner.

## Descriptions

- The one-liner of a symbol is a summary of up to 100 characters that you write with `codemap set`, and it lives in `.codemap.jsonl` at the repo root. Commit that file, and `.codemapignore` if the repo has one, with the code.
- The doc comment is independent of the one-liner: it may be the source of the summary, and editing it never makes a one-liner stale. Where a symbol has no stored one-liner and the first sentence of its doc comment fits 100 characters, that sentence is its one-liner and you need not write one.
- `check` flags a symbol that has no one-liner or a stale one. It has no limit on the length of a doc comment: leave doc comments as they are. A function of fewer than 3 lines needs no description.
- A folder takes its description from a folder file when the language has one (`__init__.py` in Python), or else from `.codemap.jsonl`.
- `show` hides private symbols unless you pass `--private`. The parser of each language defines what is private.

## Notes from `check`

`check` writes a note on stderr when it could not look at some code. Read every note:

- Git cannot make the diff (no git repository, unknown ref): it checks every symbol.
- A file does not parse: the file is named and not checked.
- Code files have no parser (for example `.gd` files with no Godot plugin installed): they are counted and not checked. Tell the user which plugin is missing. If the user says the repo does not need a map of that code (for example vendored or native code), run `codemap ignore` for those extensions and commit `.codemapignore`. Never ignore an extension without the user's decision.

## How to use it

0. **Fill the map before you use it.** Run `codemap check`. If it lists symbols, write a one-liner for each (`codemap todo --all` lists them with their signatures; read a symbol with `codemap get ID --body` when its name is not enough), store them with `codemap set`, and repeat until `check` prints 0 issues. A repo that commits `.codemap.jsonl` needs this once, and later only for the symbols a change touches.
1. **Before you search or read files**, run `codemap show` on the area you work in, then `codemap get` on the symbols that look relevant. When you know a name, `codemap find NAME` gives its file and lines, and `codemap get ID --body` prints it. The code map does not list callers, because calls can be dynamic: search for them with `rg -n 'NAME'`. The folder outline gives the member count of each module. For a module with many members, filter its outline (`codemap show pkg/mod.py | grep -i WORD`) instead of reading all of it.
2. **After a change that adds or changes a public class or function**, run `codemap check --since HEAD` and write a one-liner for every symbol it lists.
