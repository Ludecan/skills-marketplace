# Plan and commit templates

Used in Full Planning Mode only.

<plan_style_guide>

File name: `plans/<YYYYMMDD_HHMM>_<task-name>-plan.md` (timestamp, then the task name in kebab-case)

```
## Plan: {Task Title (2-10 words)}

{TL;DR - what is being built, why, and how it fits the codebase. 2-4 sentences.}
**Phases ({3-10})**

1. **Phase {N}: {Phase Title}**
   - **Objective:** {Single clear goal for this phase}
   - **Files/Functions to Modify/Create:** {List}
   - **Tests to Write:** {Specific test names or descriptions}
   - **Steps:**
     1. Write failing tests for {behaviour}
     2. Run tests - confirm they fail
     3. Implement {minimal code}
     4. Run tests - confirm they pass
     5. Lint / format

**Open Questions ({1-5})**
1. {Clarifying question? Option A / Option B}
```

Rules:
- No code blocks in the plan file - describe changes in prose and reference file paths
- No manual testing or validation steps unless explicitly requested by the user
- Each phase should touch 1-3 files maximum
- TDD red/green cycle must be contained within a single phase (no spanning phases)

</plan_style_guide>

<git_commit_style_guide>

Format: `<type>(<scope>): <short description>`

Types: `feat`, `fix`, `test`, `refactor`, `chore`, `docs`
Scope: module or subsystem (e.g., `annotation-parser`, `frame-matcher`, `eval`, `training`)

Body: 2-4 bullet points describing what changed and why.

Example:
```
feat(annotation-parser): add CVAT XML frame extraction

- Parse <image> tags to extract frame_id and label metadata
- Match frame_id against detection outputs by timestamp offset
- Add unit tests covering missing frames and duplicate annotations
```

</git_commit_style_guide>
