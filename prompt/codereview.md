# Thorough Python Code Review

Perform a thorough code review of `<file or PR>`.

## Goals

- Identify correctness, security, concurrency, performance, API, and maintainability issues.
- Trace behavior for edge cases and common misuse patterns.
- Find bugs that tests may miss, not only style problems.

## Required output

1. Report findings only, ordered by severity: critical, high, medium, low.
2. For each finding include:
   - The exact file and line/range.
   - What is wrong.
   - Why it is wrong.
   - A concrete scenario or minimal reproducer.
   - A recommended fix.
   - A suggested test.
3. State assumptions and missing context.
4. End with a short summary.

## Rules

- Do not report speculative issues without explaining the trigger.
- Do not invent APIs or inspect code not provided.
- Verify Python syntax and runtime behavior against the surrounding repository.
- Distinguish bugs from preference/style.
- Do not claim a line is unsafe unless the data/control flow supports it.
- Include positive observations only where relevant.

## Review especially

- Exceptions, state mutation, resource handling, typing, and public API behavior.
- Off-by-one errors, race conditions, timeouts, and cancellation.
- Input validation, error recovery, and failure propagation.
- Complexity, caching, iteration, and blocking operations.
- Testing gaps and undefined edge cases.
- Compatibility and adherence to established repository patterns.

# Chess Engine Domain-Specific Review

Review this chess engine implementation for correctness and search behavior.

## Verify

- Move generation, including pins, king safety, castling, en passant, and promotions.
- Attacks against kings and sliding pieces.
- Alpha-beta correctness, terminal-node handling, mate scoring, and iterative deepening.
- Time-limit behavior and thread-local metrics.
- Opening-book keying and move legality.
- Board mutation and object identity assumptions.
- Search metrics and principal-variation reconstruction.
- Any behavior that differs under white versus black.

Use position or move-sequence examples to demonstrate bugs. Do not stop at material evaluation; inspect the whole search and move-generation pipeline.
