---
name: review-changes
description: >
  Perform structured, thorough code reviews to identify defects, security issues, and maintainability concerns.
  Use it when the user asks for a review, and to review your own work after a new or heavily modified feature, or any larger or riskier change (many files, new design, shared code). Do not load it for a small, contained change such as a bug fix: reread that diff yourself.
  Trigger phrases:
    - "review this code"
    - "review my changes"
    - "code review the current diff"
    - "check this code for issues"
    - "analyze this code for bugs"
    - "review the staged changes"
    - "find problems in this code"
    - "review this file for quality"
    - "critique this implementation"
    - "audit this code"
user-invocable: true
allowed-tools:
  - Read
  - Bash(command *)
  - Glob
  - Grep
---

# Code Review Skill

Perform structured, thorough code reviews on local code and changes. Identify defects, security vulnerabilities, performance issues, and maintainability concerns. Produce actionable findings with clear severity classifications and suggested fixes.

This skill reviews local code, staged changes, and diffs. It is distinct from pull request review, which operates on remote branches and GitHub metadata.

## Act on the findings

When you review your own work, the review is not finished until you act on it. Fix every finding that shows the change misses a case the task implies, or breaks something that worked. Then run the check again. Defer only findings with a different cause, and list them in your closing lines. Never class a missed case of the task's own problem as a Nit, a Minor, or a separate issue.

## Review Workflow

1. **Gather context.** For a diff, run `git diff --cached` or `git diff <base>..HEAD`, list the files modified, added and deleted, and read the code around each hunk. For a file, read all of it, find its call sites with `Grep`, and look for the tests that cover it. For an architecture review, trace the imports across the affected modules and look for changes that cross layers. Check the language, the framework and the project conventions (linter configs, `.editorconfig`, `AGENTS.md`).
2. **Analyze.** Read each change carefully and trace the data flow. Cover these dimensions in order: correctness, security, performance, readability, maintainability, error handling, testing. For the checks of each dimension, read `references/dimension-details.md`. Do not review generated code, vendored dependencies or lockfiles unless asked.
3. **Report.** Group the findings by file and sort them by severity. Give the exact lines, the reason it matters and a concrete fix. The four severity levels and the output format are in `references/severity-and-output.md`: read it before you write the report.

When a pattern may be intentional, ask a question and do not give an order. When you are not sure whether something is a bug, report it one severity lower and say so. For a changeset of more than 500 lines of diff, report the critical and major findings first and say that the minor and nit pass was not done.

## Additional Resources

- `references/dimension-details.md` -- The per-dimension checks and the architectural review patterns.
- `references/severity-and-output.md` -- The four severity levels, the output format, and the diff-based and full-file modes.
- `references/checklist.md` -- A 131-item checklist organized by review dimension, suitable for systematic use during reviews.
- `references/anti-patterns.md` -- Common anti-patterns organized by language family with detection strategies.
- `references/review-communication.md` -- Guidance on phrasing review feedback constructively and handling disagreements.
- `examples/review-output.md` -- A complete example of a structured code review output with multiple findings across severity levels.
