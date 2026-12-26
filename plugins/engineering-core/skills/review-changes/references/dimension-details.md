# Dimension details and architectural review

Load this file for a full review. It is the long form of the dimensions in `SKILL.md`.

## Review Dimensions in Detail

### Correctness

Correctness is the highest-priority dimension. A correct program does what it is intended to do for all valid inputs and handles invalid inputs gracefully.

Check for:
- Off-by-one errors in loops and array indexing.
- Null or undefined dereferences.
- Type coercion issues (especially in dynamically or loosely typed languages).
- Race conditions in concurrent code.
- Incorrect boolean logic (De Morgan's law violations, short-circuit evaluation misuse).
- Missing `break` statements in switch/case blocks.
- Incorrect comparison operators (equality vs identity, signed vs unsigned).
- Resource leaks (unclosed file handles, database connections, network sockets).
- Uninitialized variables or fields.
- Incorrect assumptions about data ordering or uniqueness.

### Security

Security findings are almost always critical or major severity. Even seemingly minor oversights can create exploitable vulnerabilities.

Check for:
- SQL injection, command injection, path traversal, and XSS.
- Hardcoded credentials, API keys, or secrets.
- Missing authentication or authorization checks.
- Insecure cryptographic practices (weak algorithms, hardcoded IVs, ECB mode).
- Unsafe deserialization of untrusted input.
- Missing rate limiting on public endpoints.
- Overly permissive CORS or CSP policies.
- Sensitive data in logs or error messages.
- Missing input validation and sanitization at trust boundaries.

### Performance

Performance issues range from minor (unnecessary allocations in cold paths) to critical (quadratic algorithms on user-controlled input sizes).

Check for:
- N+1 database query patterns.
- Unnecessary object copying or allocation in hot loops.
- Missing indexes on frequently queried columns.
- Synchronous I/O in async contexts.
- Unbounded growth of in-memory collections.
- Missing pagination on database queries.
- Redundant computation that could be cached or memoized.
- String concatenation in loops instead of builder patterns.

### Readability

Readable code reduces the cost of future maintenance and lowers the probability of introducing bugs during modifications.

Check for:
- Unclear or misleading variable, function, and class names.
- Functions longer than 40-50 lines or with more than 3-4 levels of nesting.
- Magic numbers and strings without named constants.
- Dead code, commented-out code, or unreachable branches.
- Missing or misleading comments.
- Inconsistent formatting or naming conventions relative to the project style.

### Maintainability

Maintainable code can be modified safely and efficiently. Violations here increase the long-term cost of change.

Check for:
- High coupling between unrelated modules.
- Low cohesion within a single module (doing too many unrelated things).
- DRY violations (duplicated logic that should be extracted).
- Violations of SOLID principles.
- Missing abstractions that would simplify future extension.
- Excessive abstraction that adds complexity without benefit.
- Hardcoded configuration values that should be externalized.

### Error Handling

Robust error handling prevents silent failures and aids debugging in production.

Check for:
- Swallowed exceptions (empty catch blocks).
- Generic catch-all handlers that mask specific errors.
- Missing error logging or insufficient context in error messages.
- Inconsistent error handling patterns within the same module.
- Unhandled promise rejections or missing `.catch()` handlers.
- Error conditions that leave the system in an inconsistent state.
- Missing cleanup in error paths (finally blocks, defer statements, context managers).

## Architectural Review Patterns

When the changes span multiple files or introduce structural modifications, perform an architectural review in addition to the per-file analysis.

Assess the following:
- **Dependency direction.** Do dependencies flow from high-level modules toward low-level modules? Flag circular dependencies or dependency inversions that violate the intended architecture.
- **API surface changes.** Do modifications to public APIs maintain backward compatibility? Are new APIs consistent with existing conventions?
- **Separation of concerns.** Does each module have a single, well-defined responsibility? Flag changes that blur the boundaries between layers (e.g., business logic in a controller, database queries in a view).
- **Error propagation across boundaries.** Do errors cross module boundaries with sufficient context? Are error types appropriate for the layer they originate from?
- **Configuration and environment.** Are environment-specific values externalized? Do changes introduce new configuration requirements without documentation?

Include architectural findings in the review output under a dedicated "Architectural Observations" section after the per-file findings and before the summary.

