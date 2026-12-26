# Shared skills

This repo holds agent skills that projects share. A skill folder contains `SKILL.md` and optional resources. The repo also serves Claude Code plugins.

## Repo map

| Path | Purpose |
|---|---|
| `.claude-plugin/` | Claude Code marketplace metadata. |
| `plugins/` | Shared skills and plugin metadata. |
| `install.py` | Links skills into configured or explicit targets, with plugins from each consumer's project settings. |
| `local-repos.example.json` | Template for developer-local repo paths and harness defaults. |
| `tests/test_install.py` | Installer CLI integration tests. |
| `tests/test_codemap.py` | Code map engine tests: parser discovery and the checks that must not look clean. |
| `plugins/engineering-core/bin/` | The `codemap` launchers (`codemap` for a shell, `codemap.cmd` for Windows) that a plugin puts in the PATH. |
| `tests/test_codemap_gdscript.py`, `tests/test_codemap_javascript.py` | Code map parser tests for GDScript and JavaScript, and a mixed-language repo. |

## Repo map updates

Keep repo map changes in their own final commit.

## Commands

The installer and tests need Python and Git. They use no third-party Python packages. There is no root Makefile or Python package configuration.

Run these checks from the repository root:

```sh
uv run --no-project install.py --help
uv run --no-project python -B -m unittest discover -s tests -p 'test_*.py' -v
```

## Search scope

- Installer behavior: `install.py` and `tests/test_install.py`.
- Code map: the engine in `plugins/engineering-core/skills/codemap/`, its launchers in `plugins/engineering-core/bin/`, the parsers in `plugins/<plugin>/skills/<language>-conventions/assets/codemap_parser.py`, and `tests/test_codemap.py`.
- Developer defaults and setup: `local-repos.example.json`, ignored `local-repos.json`, `.gitignore`, and `README.md`.
- Consumer plugin selections: `.claude/settings.json` at each consumer's Git worktree root.
- Skill text: `plugins/<plugin>/skills/`.
- Marketplace metadata: `.claude-plugin/` and `plugins/<plugin>/.claude-plugin/`.

Exclude `.venv/`, `.ruff_cache/`, and `__pycache__/` from searches.

## Layers

A skill here is always generic. Project facts belong in the consumer's own instructions or project skills.

| Layer | Lives in | Holds | Example |
|---|---|---|---|
| Core | A plugin in this repo | Rules for every project and language | `write-good-code`, `planning`, `experiment-tracking` |
| Language | A `<language>-dev` plugin in this repo | Rules for one language across projects | `python-conventions`, `godot-conventions` |
| Project | The consumer repo | Project commands, exceptions, data, and local agents | `code-conventions`, `experiment-profile` |

When layers disagree, the narrower layer wins: project, then language, then core.

A core skill that needs project facts names the project skill that supplies them and stops if it is absent. For example, `experiment-tracking` needs an `experiment-profile` skill that defines comparison columns.

## Plugins

| Plugin | Skills |
|---|---|
| `engineering-core` | `planning`, `write-good-code`, `review-changes`, `make-prs`, `write-pr-description`, `write-simple-english`, `human-review-helper`, `project-instructions`, `codemap` |
| `ml-experiments` | `experiment-tracking` |
| `python-dev` | `python-conventions` |
| `godot-dev` | `godot-conventions` |
| `html-dev` | `html-conventions` |

Create a language plugin with its first consumer. Do not create an empty one.

## Use in a project

[README.md](README.md) owns setup, updates, source pins, checkout moves, and migration from old copies.

If neither CLI arguments nor developer config select harnesses, ask which harnesses the project uses. Keep Claude Code on its project-local plugin route. Use `--scope local`, not user scope.

Other harnesses use local links from `install.py`. The destination is always `.agents/skills/` inside each target. It contains generated links and `.source` only. The installer checks the explicit destination rule in the consumer's root `.gitignore`. Interactive apply asks before any write if the rule is missing. Only `y` or `yes` approves the addition.

Decline, EOF, `--check`, or non-interactive input skips a repository with a missing rule without changes, including `--enable` settings. Skips return status 1, and batches continue. Claude-only runs are exempt. Git's local `info/exclude` remains unchanged.

Keep real project instructions and `.claude/skills/` in consumer Git. Review and commit the installer's `.gitignore` addition. For unattended runs, add the explicit destination rule first. For a worktree root target, the rule is `/.agents/skills/`. Subdirectory targets use their paths relative to the worktree root, such as `/component/.agents/skills/`.

`--check` verifies settings, ownership metadata, links, and the explicit rule, not arbitrary ignore patterns or negations. Do not commit generated links or `.source`.

`local-repos.json` beside the resolved `install.py` holds developer-local repo paths and harness defaults. Git ignores this file. `local-repos.example.json` is the committed template, not an automatic fallback. Explicit CLI values replace defaults. If both target and harnesses are explicit, the installer does not read local config.

`install.py` reads plugin selections from `.claude/settings.json` at the consumer's Git worktree root. `--enable PLUGINS` merges explicit plugin names into this file before installation. Preserve unrelated settings, including permissions, and reject conflicting marketplace sources. Keep this file in consumer Git. Claude-only `--enable` updates settings without links or automatic plugin installation. See [README.md](README.md#enable-plugins-with-the-installer) for merge and check behavior.

Do not infer selections from origins, repository names, or languages. Do not add a plugin registry or a positional plugin list.

## Add or change a skill

1. Check that the rule is generic. Keep project-only paths, commands, data, tools, and numbers in the consumer's project skill.
2. Put the skill in the plugin that matches its layer. Do not repeat rules from another layer.
3. Keep the description to a one-line summary and its trigger conditions. Put scope, related skills, and prerequisites in the body.
4. Keep `SKILL.md` short. Move detail to files in the skill folder, one link deep.
5. Raise the plugin `version` in `plugins/<name>/.claude-plugin/plugin.json`.
6. If a skill changes name, location, or responsibility, update the ownership table in `engineering-core:project-instructions`. Update it for new or removed skills too.
7. Run the automated tests from the Commands section before merge.

A consumer override can indicate that a shared rule is too specific. Check the layer before a new exception.

## Tools in code

When a skill automates a step with a tool in code (such as `codemap`), every error message of the tool must say the cause and, when it can, how to fix it: name the bad input, say what is valid, and suggest the nearest valid one (for example, the closest path or id). A request that finds nothing must say so, not print an empty result or a clean report. Never end with a bare traceback for an error the user can cause. Add a test for each message.
