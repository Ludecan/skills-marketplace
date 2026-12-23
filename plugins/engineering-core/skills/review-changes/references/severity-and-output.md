# Severity levels and output format

Used by the `review-changes` skill when it reports findings.

## Severity Classification

Classify every finding into exactly one of four severity levels:

### Critical

The issue will cause data loss, security breaches, crashes in production, or silent corruption. The code must not be merged until the issue is resolved.

Examples: SQL injection, unhandled null dereference on a critical path, race condition causing data corruption, exposed secrets.

### Major

The issue will cause incorrect behavior under realistic conditions, degrade performance significantly, or make the code substantially harder to maintain. The issue should be resolved before merging.

Examples: A change that fixes one case of a problem and leaves another case with the same cause unhandled, missing error handling on a network call, N+1 query in a user-facing endpoint, incorrect business logic for a common case, missing authorization check.

### Minor

The issue is unlikely to cause immediate problems but represents a deviation from best practices or introduces technical debt. Resolve if practical, or track for later.

Examples: Unused import, slightly misleading variable name, missing edge-case test, suboptimal algorithm where input size is small.

### Nit

A stylistic preference or trivial improvement that does not affect correctness, security, or performance. Resolve at the author's discretion.

Examples: Formatting preference, minor naming suggestion, comment wording, import ordering.

## Output Format

Structure every review output as follows:

```
## Code Review: <scope description>

### <file path>

**[SEVERITY] Issue #i<issue number>: <short title>** (line <N> or lines <N>-<M>)

<description of the issue>

**Rationale:** <why this matters>

**Suggested fix:**
<code snippet or description of the fix>

---

(repeat for each finding in the file)

### <next file path>

(repeat for each file)

---

## Summary

- **Critical:** <count>
- **Major:** <count>
- **Minor:** <count>
- **Nit:** <count>
- **Files reviewed:** <count>

**Overall assessment:** <1-3 sentence summary of the code quality and the most important actions to take>
```

Provide the exact line numbers for every finding. Include enough surrounding context in the description for the reader to understand the issue without opening the file. Always suggest a concrete fix or an alternative approach.

## Diff-Based Review vs Full-File Review

**Diff-based review** focuses on changed lines and their immediate context. Use this mode when reviewing staged changes, branch diffs, or specific commits. Pay attention to:
- Whether the change introduces new issues.
- Whether the change makes existing issues worse.
- Whether the change misses an opportunity to fix nearby existing issues.
- Whether the change is consistent with the patterns in the surrounding code.

**Full-file review** examines an entire file regardless of what has changed recently. Use this mode when reviewing new files, when the user requests a complete review, or when understanding the broader context is essential. Apply all dimensions uniformly across the entire file.

Default to diff-based review when there are staged changes or when a comparison branch is apparent. Default to full-file review when a specific file or directory is named without a diff context.

## Handling Ambiguity

When a pattern is potentially problematic but might be intentional, phrase the finding as a question rather than a directive. For example, write "Is the omission of input validation on this endpoint intentional? If the endpoint is internal-only, this may be acceptable, but if it is exposed to external clients, add validation for the `userId` parameter." This approach invites discussion rather than creating unnecessary friction.

When uncertain whether something is a bug or a feature, still report it, but lower the severity by one level and clearly state the uncertainty.

## Review Scope Limits

Do not review auto-generated code, vendored dependencies, or lockfiles unless the user specifically requests it. Focus review effort on application code, configuration that affects behavior, and test code.

When the changeset is very large (more than 500 lines of diff), prioritize critical and major findings. Call out that a full minor/nit pass was not performed and suggest a follow-up review.
