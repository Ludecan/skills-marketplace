# <Project name>

## Project overview

<What the project does, in 2-4 lines.>

**Stack:** <languages, frameworks, tools>

This AGENTS.md file is kept intentionally lean. Avoid cluttering with instructions and use progressive disclosure when context starts to grow.

## Code map

<If a repo language has a code map parser (in its language plugin, such as `python-dev`), keep the text below, and replace `<skills folder>` in each command with the folder that holds the installed `codemap` skill (there is no `codemap` command on the PATH). For the code of a language without one, add a repo map: every directory and key file with one line on its role, and the rule to update it in its own final commit.>

The `codemap` skill gives a live outline of the code of this project: folders, modules, classes and methods, each with a one-line description. Use it to see what exists and where it lives before you search or read files, and to decide where new code belongs.

- `python3 <skills folder>/codemap/assets/codemap.py --root . show [PATH] [--depth N]`: the outline of a folder, a module or a symbol. A `~` before a description means the code changed after the description was written.
- `python3 <skills folder>/codemap/assets/codemap.py --root . get ID [ID ...]`: the one-liner and the doc comment of each symbol; `--summary`, `--doc` and `--body` pick the one-liner, the doc comment and the source.
- Fill the map before you use it: `python3 <skills folder>/codemap/assets/codemap.py --root . check` lists the symbols that have no one-liner. Write a summary of up to 100 characters for each one and store it with `set`, until it prints 0 issues.
- `python3 <skills folder>/codemap/assets/codemap.py --root . find NAME`: the ID and lines of each symbol with this name.
- When your change adds or changes a public class or function, run `python3 <skills folder>/codemap/assets/codemap.py --root . check --since HEAD` and write a one-liner for each symbol it lists. Read its notes on stderr: they name the code it could not check.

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
