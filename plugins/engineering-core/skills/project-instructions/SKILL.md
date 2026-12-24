---
name: project-instructions
description: How to create, fix or audit a project's agent instructions, `AGENTS.md` and the project's skills. Use when a repo has no `AGENTS.md` file, when it lacks a code map, commands or search scope, when you write a project skill such as `code-conventions` or `experiment-profile`, or when the user asks to set up, audit, trim or clean up the instructions or skills.
---

# Project instructions

The skills in this plugin read the repo's instructions file for the code map, the commands and the search scope. Without that structure they cannot work. The file is the only place for the code map: not a `docs/` file, not the README.

## Which file

- The instructions live in `AGENTS.md` at the repo root. All the content goes there.
- `CLAUDE.md` at the repo root holds only the line `@AGENTS.md`, so Claude Code reads the same text. It has no other content.
- If a repo has its instructions in `CLAUDE.md` or `.claude/CLAUDE.md`, move the content to the root `AGENTS.md`. Then make the root `CLAUDE.md` hold only the import line, and delete `.claude/CLAUDE.md`. An import resolves relative to the file that contains it, so a nested file must use `@../AGENTS.md`.
- Keep one source. Never copy the content into two files.

## Who owns what

The agent instructions of a project come in three layers. Each part owns one responsibility, and each responsibility is owned by one part only. Put a rule in the part that owns it, and nowhere else. When layers disagree, the narrower layer wins: project, then language, then core.

| Part | Layer | Lives in | Owns |
|---|---|---|---|
| `AGENTS.md` | project | the project repo | Project overview and stack, code map, commands, search scope, gotchas. Loads on every turn. |
| `code-conventions` | project | the project's `.claude/skills/` | Project coding rules and exceptions to the core and language rules. |
| `experiment-profile` | project | the project's `.claude/skills/` | Experiment layout, metrics, comparison columns, promotion and domain pitfalls. |
| `engineering-core:project-instructions` | core | marketplace | The structure of `AGENTS.md` and the rules for project skills (this skill). |
| `engineering-core:planning` | core | marketplace | Multi-phase plans, the commit per phase and the proposal of PR slices. |
| `engineering-core:write-good-code` | core | marketplace | How to write any code: smallest change, scope while coding, style, tests, comments. |
| `engineering-core:review-changes` | core | marketplace | Code review of a change. |
| `engineering-core:make-prs` | core | marketplace | The PR flow: check the work with the user, split it into small PRs, open them. |
| `engineering-core:write-pr-description` | core | marketplace | The text of a PR description. |
| `engineering-core:write-simple-english` | core | marketplace | The English of all text the agent writes. |
| `engineering-core:human-review-helper` | core | marketplace | Walking a human through a large change. |
| `ml-experiments:experiment-tracking` | core | marketplace | The experiment procedure: records, naming, reproducibility, comparison, grid runs. |
| `python-dev:python-conventions` | language | marketplace | Python rules for every project that uses Python, including lint and tests after a change, dependencies and versioning. Ships the Python parser of the code map. |
| `godot-dev:godot-conventions` | language | marketplace | Godot and GDScript rules for every project that uses Godot, including format, lint and tests after a change. Ships the GDScript parser of the code map. |
| `html-dev:html-conventions` | language | marketplace | HTML, CSS and JavaScript rules for every project without a build step. Ships the JavaScript parser of the code map. |
| `engineering-core:codemap` | core | marketplace | The code map tool for every language: the outline of a repo and the check of the symbols a change touched. |

Shared skills reach a project through a Claude Code plugin or local relative symlinks to a separate skills checkout. The installer creates these links. Project instructions and real project skills stay in the project repo.

Project skills can also live where another agent runtime reads them, such as `.opencode/skills/`. (`.agents/skills/` holds only the installer's generated links.) They are project skills like the ones in `.claude/skills/`, but each runtime loads only its own folders. Note which runtimes load each folder: a rule in a folder that a runtime does not load does not exist for that runtime's agents.

A project's work process that every session needs (its method, its tracker and how items close, its review and commit flow) stays in `AGENTS.md`, in sections after "Gotchas". Detail for one workflow (one tool, one kind of test, one runtime) goes in a project skill for that workflow.

Edits through an installed link change the shared source. Edit that source deliberately in its own repo. Never edit the plugin cache. Keep project-only rules and exceptions in project skills. If a shared rule is wrong for every project, propose a change in the shared source repo.

## Structure

Follow [the template](assets/AGENTS.template.md). Sections, in this order:

1. **Project overview**: what the repo does and its stack, in 3-6 lines.
2. **Code map**: how the agent sees the structure of the repo. When a repo language has a code map parser (for example the one in `python-dev:python-conventions`), the section names `engineering-core:codemap` and its commands, as in the template. For the code of a language without one, it holds a manual repo map (every directory and key file with one line on its role) and the rule to update it in its own final commit. [The contract](references/code-map-contract.md) defines the tool and what a parser ships.
3. **Commands**: how to install, run, test and lint. Real commands only.
4. **Search scope**: directories and tools that are large or noisy, and how to exclude them.
5. **Gotchas**: project-specific pitfalls, quirks, or non-obvious behaviors that agents should be aware of, so they don't need to be rediscovered each time.

Additional sections are allowed, but these must exist.

## Rules

These rules hold for `AGENTS.md` and for every project skill (for example `code-conventions` or `experiment-profile`).

- Avoid redundant, duplicate or contradicting instructions. Write a fact only in the part that owns it (see "Who owns what"), and link to the owner from anywhere else. A rule that applies in every session and every runtime lives in `AGENTS.md`, and skills point to it. A rule for one workflow lives in that workflow's skill, and `AGENTS.md` keeps at most a pointer. Commands that a skill owns are listed only in that skill.
- Never write a path that exists on one machine only, such as a home folder or a mounted disk. Name a shared location, or ask the user for one.
- Gotchas and pitfalls list only what still bites and what an agent would not assume. No history: not which change fixed a bug that is gone. When a fact stops being true, delete it.
- No incident stories in any rule ("on <date> this took 38 minutes"). Keep the short reason when it changes what the agent does; git history keeps the story. A user's ruling keeps its date ("(user 2026-12-21)"): it shows the rule came from the user.
- A claim about what the code or a tool can do must match the code. Check it when you write it, and when you audit.
- A rule that a tool, hook or test enforces needs one line and the name of the enforcer.
- Other files, code, hooks and tests can cite a section by its name (`AGENTS.md "Long runs"`). Keep the name, or update every citation in the same change.
- Write only what the agent cannot see from the code. No style rules that a linter enforces.
- Do not add sections that tell the agent to use `write-good-code`, `planning` or another skill: their descriptions already do that. A pointer that sends one rule or command to the skill that owns it is a link, not such a section; it is needed when the owner is in a folder that some runtime does not load.
- Keep the file short. It loads on every turn, so a long map costs context each time. Trim detail that a directory listing shows.

## Setting up a repo

1. Read the repo: top-level tree, README, `pyproject.toml` or build files, the Makefile, CI config.
2. Fill the template from what you found. If a repo language has a code map parser, put the real folder of the `codemap` skill in the commands of the `Code map` section, then run its `parsers` and `show` commands at the repo root, to check that the tool finds the parsers and works there. Ask the user only for what you cannot find, for example gotchas.
3. Check every path and command in it exists or runs.
4. Show the file to the user before committing it.

## Auditing an existing setup

Audit the instructions regularly, and when the user asks to trim or clean them up: follow [the audit procedure](references/audit.md). It reads `AGENTS.md` and every project skill together, reports the findings first, and edits only after the user decides. `scripts/check_instructions.py` does the mechanical checks.
