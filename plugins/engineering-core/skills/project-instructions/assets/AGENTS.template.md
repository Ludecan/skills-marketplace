# <Project name>

## Project overview

<What the project does, in 2-4 lines.>

**Stack:** <languages, frameworks, tools>

This AGENTS.md file is kept intentionally lean. Avoid cluttering with instructions and use progressive disclosure when context starts to grow.

## Code map

<If a repo language has a code map parser (in its language plugin, such as `python-dev`), keep the text below. For the code of a language without one, add a repo map: every directory and key file with one line on its role, and the rule to update it in its own final commit.>

`codemap` gives a live outline of the code of this project: folders, modules, classes and methods, each with the first line of its doc comment (a symbol with no doc comment shows its signature). Use it before you look for code with `ls`, `find`, `rg` or `grep`, to find where something lives by its name or its description, and to decide where new code belongs. It does not search the text inside functions: use `rg` for that.

- `codemap show [PATH] [--depth N | --budget TOKENS] [--match REGEX]`: the outline of a folder, a module or a symbol. `--depth` counts kinds of thing below PATH: 1 is folders, 2 adds modules, 3 symbols, 4 members. `--match 'word|synonym'` keeps the matching lines, and with no PATH it searches the whole repo. `--since REF` puts a `~` before the description of a symbol whose code changed since REF while its doc comment did not.
- `codemap get ID [ID ...] [--body]`: the signature and doc comment of each symbol, or its source lines. Give every id you need in one call.
- `codemap show --budget 5000` prints the outline of the whole repo, as deep as fits in 5000 tokens. Run it when you do not know where something lives.
- See the `codemap` skill for the other commands.

## Commands

```
<install command>
<run command>
<test command>
<lint command>
```

## Search scope

<Directories that are large or noisy (dependency installs such as `.venv` or `node_modules`, data, outputs, logs), which ones the search tool skips on its own, and the exclude flags to pass to `grep -r`, `find` or `ls -R`. Fill this section with the folders of this repo. If there are none, write "None".>

## Gotchas

<Project-specific traps the code does not show. If there are none, keep this section empty and add a note for filling as they appear.>
