# Audit the agent instructions

This procedure checks a repo against the rules in [SKILL.md](../SKILL.md) ("Who owns what", "Rules"), across every instruction file at once. Its result is a findings report first, and edits only after the user decides.

## 1. Collect the files

- The instructions file (`AGENTS.md`, and `CLAUDE.md` if it holds more than `@AGENTS.md`) and every skill folder: `.claude/skills/`, `.agents/skills/`, `.opencode/skills/`, `.pi/` and any other agent runtime the repo configures.
- For each skill, decide who owns it: project-owned (edit it), shared from a marketplace or another repo (do not edit it here: report its findings as proposals for its source), or generated. A `version` field, a `.source` file, an install link or generic text with no project names suggests a shared skill. If you cannot tell, ask.
- For each folder, note which runtimes load it (Claude Code, opencode, pi, Codex...).
- Run the mechanical checks: `uv run --no-project python scripts/check_instructions.py --root REPO [--shared FILE]... FILE...` (the path is relative to this skill). Pass each shared skill with `--shared`: its example file names are placeholders, so only its own links and citations are checked. It prints word counts per file and section, missing paths, broken `FILE.md "Section"` citations and dated incident sentences. Its output is a list of candidates: read each one before you report it.

## 2. Find the problems

Read every file in full. Check each rule against the other files and against the code.

| Kind | What to look for |
|---|---|
| Contradiction | Two files, or two parts of one file, give different rules for the same case. Quote both. |
| Duplicate | The same rule in two or more places, also in other words. Name every place. |
| Stale | A claim that the code no longer supports: a feature called missing that exists, a path, flag, command or file that is gone, a count that changed. Verify it in the code before you report it. |
| Broken reference | A link or path that does not resolve; a citation of a section whose heading was renamed. Also search the code, hooks and tests for citations of section names. |
| Ambiguous | A rule whose scope is unclear (every session, or only when X?), a rule for one runtime written as if for all, two rules whose relation is not stated. |
| Unreachable | A rule that tells an agent to use a skill or file that its runtime does not load. |
| Verbose | Incident stories in rule text, command lists that a skill already owns, repo-map rows longer than one line, paragraphs that explain a feature only its users need. |
| Enforced | A rule that a tool, hook or test enforces, written as more than one line. |
| Machine-specific | A home folder, a mounted disk or another path that exists on one machine only. |
| Overlapping skills | Two skill descriptions that trigger on the same request, or a description that does not match the body. |
| Conflict with the runtime | A rule that fights the runtime's own defaults or the user's memory files without saying that it overrides them. |

## 3. Report, then ask

Report before you edit. Group the findings by kind, most important first: contradictions, stale claims, unreachable rules, then duplicates, verbosity and ambiguity. For each finding, give the file and line, a quote, and the fix you propose, including the owner you choose for each duplicate ("Rules" in SKILL.md). Give the word counts of the largest files and sections, and an estimate of the size after the fixes. List the findings in shared skills separately, as proposals for their source.

Ask the user to decide each contradiction. Do not pick a side yourself: either side can be the intended rule.

## 4. Apply

- Back up each file before a large rewrite. Keep every rule: move it, merge it or point to it, but do not drop one unless the user agrees. Before you finish, compare the old and new texts rule by rule.
- Keep the section names that other files, code, hooks or tests cite, or update every citation in the same change.
- Replace a false capability claim with the true statement. A missing capability that the instructions need gets a work item in the project's tracker, if it has one.
- Run the project's checks that read these files (tests, status or lint scripts), then run `scripts/check_instructions.py` again: no new missing paths or broken citations.
- Report the result: what changed for each finding, the word counts before and after, where you did not follow the user's preferred owner and why, and the findings left for shared skills.
