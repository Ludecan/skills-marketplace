---
name: codemap
description: Reference of the `codemap` tool, the code map of a repo, in every language that has a code map parser. Use it to see the other commands (`check`, `sync`, `parsers`, `ignore`), to set up or change what a repo maps, or to add a language.
---

# Code map

The `Code map` section of `AGENTS.md` tells you how to look around a repo with `codemap show` and `codemap get`. This skill is the rest of the reference. The code map contract (`references/code-map-contract.md` in the `project-instructions` skill) defines the commands, the parsers and the files. The tool uses only the Python standard library.

`codemap` is on the PATH of the Bash tool when the `engineering-core` plugin is enabled. Without it, run `python3 <skill folder>/assets/codemap.py`. Run it from the root of the repo, or pass `--root <repo root>`.

## Commands

- `codemap show [PATH] [--depth N | --budget TOKENS] [--match REGEX] [--since REF] [--private]`: the outline of a folder, a module or a symbol. `--match 'a|b'` with no PATH searches the whole repo. `--since REF` puts a `~` before the description of a symbol whose code changed since REF while its doc comment did not.
- `codemap get ID [ID ...] [--body]`: the signature and doc comment of each symbol, or its source lines.
- `codemap check [PATH] [--since REF]`: the public symbols with no doc comment. With `--since REF`, only the symbols touched since that git ref, and the ones whose code changed while their doc comment did not.
- `codemap sync [FILE] [--budget TOKENS]`: write the names of the repo to `CODEMAP.md`.
- `codemap parsers`: the parser of each file extension, and where it was found.
- `codemap ignore EXT [EXT ...] [--remove]`: stop or start mapping the files with these extensions in this repo. It writes `*.EXT` lines to `.codemapignore`, which also lists the paths that need no doc comment.

## Descriptions

- The description of a symbol is the first non-empty line of its doc comment, so write a doc comment whose first line says what the symbol does. There is nothing else to keep up to date.
- A symbol with no doc comment shows its signature. A folder takes the doc comment of its `__init__.py` (or the folder file of the language), or the first line of its README.
- `show` hides private symbols unless you pass `--private`. The parser of each language defines what is private.

## Notes from `check`

`check` writes a note on stderr when it could not look at some code:

- Git cannot make the diff (no git repository, unknown ref): it checks every symbol.
- A file does not parse: the file is named and not checked.
- Code files have no parser (for example `.gd` files with no Godot plugin installed): they are counted and not checked. If the user says the repo does not need a map of that code (for example vendored or native code), run `codemap ignore` for those extensions and commit `.codemapignore`. Never ignore an extension without the user's decision.

## Keeping `CODEMAP.md` up to date

`CODEMAP.md` is generated. Run `codemap sync` when the work adds, moves, renames or removes a folder, module, class or function, and commit it on its own. No agent needs to edit it.
