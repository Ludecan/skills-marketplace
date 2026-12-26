---
name: planning
description: >
  Multi-phase implementation planning workflow. Load it before you write code for complex work that needs a structured plan: multi-file feature work, cross-module behavior changes, data schema or interface changes, or work likely to need 3+ commits. Do not load it for a small, low-risk task (a single-file bug fix, a docs-only edit, a small test-only update): implement it directly with the smallest change, run targeted verification and summarize what changed and why.
---

# Planning

This workflow is for complex or multi-phase work. If a task that started small grows into one of the cases in the description, switch to this workflow before you continue.

# 1. Analyze the Request and Clarify Before Researching
Understand the user's request and determine success criteria. 
If the task is ambiguous, under-specified, or has more than one reasonable interpretation,
ask the user clarifying questions BEFORE researching. Surface things like:
- Scope boundaries (what is in / out of this task)
- Target data formats or interfaces if unclear
- Success criteria (what does "done" look like)
- Any constraints not stated explicitly (performance, compatibility, deadlines)

Only proceed to research once the task is concrete enough to write a focused brief.
Do not invent assumptions to avoid asking - a clarifying question is cheaper than a wrong plan.

# 2. Research
Research the existing codebase with a clear research brief:
- What patterns and utilities already exist in the codebase, check the code map in `AGENTS.md`.
- What data formats, file structures, or schemas are relevant
- What conventions (naming, testing, logging) are already established
- Any related prior code for the specific problem

# 3. Draft a Plan
Based on research findings, write a multi-phase plan (3-10 phases) following the plan template in `references/plan-templates.md`.

Each phase must:
- Have a single, focused objective
- Follow TDD: write failing tests → write minimal code → confirm tests pass
- Be independently committable

# 4. Present Plan and Pause for Approval
Share the plan synopsis in chat. Highlight open questions or design choices.

**MANDATORY STOP** - wait for the user to approve or revise the plan before proceeding.

# 5. Write Plan File
Once approved, write the plan to `plans/<YYYYMMDD_HHMM>_<task-name>-plan.md`. Get the timestamp from `date +%Y%m%d_%H%M` so plans sort by creation time.

`plans/` is part of the repo. Commit the plan file in the first commit of the branch, so the plan is reviewed with the work and a reviewer or agent can read it later.

# 6. Execute Phases (repeat per phase)

For each phase:

## 6.1 Execution
Execute the task considering:
- The specific phase objective
- Relevant files and functions identified by the research step
- The tests to write (from the plan)
- Any constraints (e.g., "match the existing API/dataclasses", "use pytest fixtures already in conftest.py")
- Follow strict TDD and report back with a phase summary

## 6.2 Verification
After execution completion, verify success considering:
- The phase objective
- Expected test outcomes
- Review uncommitted changes and return one of: `APPROVED` / `NEEDS_REVISION` / `FAILED`

## 6.3 Handle verification results
- `APPROVED` → proceed to commit step
- `NEEDS_REVISION` → use verification feedback and go back to execution step for a revision pass; re-verify after
- `FAILED` → **MANDATORY STOP**, present the failure to the user and ask for guidance

## 6.4 Commit
Generate a git commit message following the commit template in `references/plan-templates.md` and **present it in chat**.
**MANDATORY STOP** - user makes the commit and confirms readiness to continue.

**Do not skip this step.** A phase is not finished - and you must not describe
it as "complete", summarize it, or ask about the next phase - until the
commit message for it has been generated and shown in the same response as
the phase summary. Passing tests and a clean lint are necessary but not
sufficient; the commit message is a required deliverable of every phase,
not an optional extra you provide only if asked.

# 7. Final Report
First, if the plan no longer matches what you built, update its phases and commit the plan file. Keep the goal text as it was approved, so the goal can be checked against the result. Then, when all phases are complete, summarize the overall result in chat, including:
- Overall summary of what was built and why
- All phases completed (checklist)
- Full list of files modified/created
- Key functions/classes added
- Test coverage summary
- Unrelated bugs and cleanups recorded during execution
- Recommended next steps

# 8. Code Map
The code map in `AGENTS.md` is checked when the work is wrapped up, in the final checks of the `make-prs` skill. Record in the final summary any new top-level directory or module, or any moved, renamed or removed key path, so that step has it.

---

The plan file and commit message templates are in `references/plan-templates.md`. Read it when you write the plan.

---

## Constraints
- You NEVER skip the plan approval pause
- You keep commit pauses at real phase boundaries; do not create extra stop points for trivial follow-up edits that are still part of the same phase
- You do not start execution without a research pass first
- You do not fix unrelated bugs during execution. Record them in the final report and tell the user
- You NEVER end a phase turn without presenting that phase's commit message - a phase summary without one is incomplete, not just terse
