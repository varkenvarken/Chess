# Engine data-structure and search optimization plan

## Goal and constraints

Speed up `engine/core.py` search and its supporting board representation in `engine/data.py` without changing the REST API or its JSON shape. Keep `ChessBoard`, `Field`, `Piece`, `Move`, `Side`, and `PieceType` as the readable/public boundary model unless profiling proves a particular compatibility-safe change is worthwhile. The engine may use a private, compact representation during search and convert at its boundary.

This is a plan only; it deliberately does not prescribe a large rewrite before measuring the current implementation.

## Findings from the current implementation

The dominant costs are likely to come from repeated per-node allocation and Python-level object/dictionary work, rather than from the small `Piece` dataclass alone:

1. **Every simulated move copies all pieces.** `ChessEngine._apply` creates a new dictionary and a new `Piece` object for every occupied square for every child position. It then creates another moved-piece object. The cost scales with pieces on the board, and it happens throughout the search tree.
2. **Legality checking repeats that cost.** `_legal_moves` calls `_apply` for each pseudo-legal move to test king safety, even though search later applies selected legal moves again.
3. **Board access is heavyweight for an 8x8 board.** `Field((x, y))` constructs/looks up tuple-enum values in hot loops, and dict lookups hash enum objects. The engine repeatedly scans dict entries to find kings or attackers.
4. **Attack detection scans all pieces.** `_is_square_attacked` checks each piece and may walk a sliding path, with repeated `Field` construction and occupancy lookups. `_is_in_check` also searches the position to find the king.
5. **Search allocates many small objects.** `Move` dataclasses and tuples for principal variations are produced frequently. This matters after board-copy costs are reduced, but should be optimized only after measurement.
6. **Some costs are outside the hot path.** `_position_key` sorts pieces for opening-book lookup; this is only done at root/opening-book loading and is unlikely to dominate normal search. `ChessBoard.apply` is used for actual game moves rather than every search node.

The current `Piece` and `Move` dataclasses are valuable for readability and API serialization. Replacing them globally with NumPy records or less readable structures would create compatibility risk without necessarily making Python scalar operations faster.

## Recommended architecture

### Keep the public model; add a private search position

Keep `ChessBoard.board` as the existing mapping of `Field` to `Piece` at the API/game boundary. At entry to engine operations, convert that mapping once into a private `Position` optimized for search. Search and move generation use this private value; the chosen move is converted back to the existing public `Move` type. The REST layer continues to serialize the same `Field`/`Piece` data and returns the same JSON fields.

This boundary is especially appropriate here because the server reads and writes `game.board.board` directly, tests assign dictionaries to it, and API responses include per-piece `moved` and `special` flags. Avoid silently changing the meaning or mutability of that surface.

### First-choice representation: 64 compact cells plus incremental metadata

Use a fixed 64-square array, indexed as `rank * 8 + file` (or another single documented convention), instead of a dict keyed by `Field`. An empty square has a sentinel code. Occupied cells store a compact integer code for side, piece kind, and the compatibility-relevant `moved`/`special` flags. A `bytearray` is suitable if the encoding fits in one byte; a Python list of small integer codes is also a reasonable initial choice and may be faster for scalar reads/writes. Benchmark both rather than assuming the packed buffer wins.

Keep frequently needed state alongside the cells:

- Cached king square for each side, updated when a king moves.
- Castling eligibility/rights, or retain equivalent moved-state information needed by the current rules.
- En-passant target/victim information, updated by each move.
- Optional incremental material total, updated on captures and promotions.

The representation must preserve current engine semantics, including the distinction between `moved` and `special` used for pawn double steps, en passant, and castling. Public conversion must reconstruct the same `Piece` values and flags. Do not replace these with chess-standard assumptions that the existing rules do not already enforce.

A bitboard design (one 64-bit integer per piece/side) is a possible later optimization. Python integers make bit operations effective, but adopting it immediately would expand the rewrite surface, especially for flags, promotions, and compatibility. Start with compact cells and use benchmark evidence to decide whether bitboards are justified.

### Make/unmake instead of copying each child

Introduce private `make_move` / `unmake_move` operations. Search applies a move to one mutable `Position` and restores it after recursion using a small undo record containing only changed squares and prior metadata. A normal move changes at most two squares; captures, en passant, castling, and promotion change a few more. This replaces per-child O(number of pieces) copies and per-piece object allocations with O(1) updates.

Use a disciplined `try/finally` around recursive search so timeout exceptions and other early exits always restore the position. Undo records should capture exact prior cell values and metadata rather than attempting to reverse logic heuristically. Add assertions in tests/debug paths that make followed by unmake restores a byte-for-byte/equality-identical position.

For legal move filtering, temporarily make each pseudo-legal move, test the cached king square against attacks, then unmake it. The same mechanism should be used in recursive search. This eliminates the current cloned `_apply` position for every legality probe and avoids applying the selected move a second time to a newly allocated board.

### Use integer squares and precomputed geometry in hot loops

Use integer square indices internally for move starts/ends and occupancy. Precompute immutable tables for knight/king destinations, pawn attack destinations by side, and slider rays/directions for each square. This removes repeated bounds checks and `Field((x, y))` enum construction. Sliding movement still stops on occupied cells; attack detection should use the same compact occupancy and geometry.

Initially retain `Move` objects at the public boundary, but consider a packed internal move (start index, end index, promotion code, special flags) if profiling shows move-object creation to be significant after board copies are eliminated. Convert only root candidates / final result to `Move` as appropriate. Do not expose packed move values to API callers.

### Avoid a NumPy dependency initially

NumPy is unlikely to help the main search loop: the board has only 64 entries, operations are scalar and branch-heavy, and allocating or indexing NumPy arrays from Python adds overhead. A compact Python list/bytearray and integer bit operations should be simpler and faster for this workload. Consider NumPy only if later profiling identifies a genuinely vectorizable operation (for example evaluating many independent positions in a batch); that is not how the current recursive search operates.

## Implementation sequence

### Phase 0 — Establish a trustworthy baseline

- Run the existing test suite and retain its results.
- Add repeatable benchmarks for fixed positions and fixed search depths, recording nodes/second, elapsed time, `positions_evaluated`, and peak allocations if practical. Include the starting position and positions exercising captures, castling, en passant, and promotion.
- Use `cProfile`/`line_profiler` or equivalent to confirm time in `_apply`, `_legal_moves`, attack detection, and evaluation. Keep profiling instrumentation out of production hot paths where possible.
- Compare deterministic search settings; the engine's wall-clock timeout and random opening-book choice can make elapsed-time/move comparisons noisy. Benchmark positions outside the opening book or seed/control randomness.

### Phase 1 — Improve the existing representation with low-risk changes

- Cache or avoid repeated king searches where safely possible, and use direct coordinate/index conversions instead of constructing `Field` values in the innermost loops where that can be done without changing the representation.
- Avoid allocating a new `Piece` for every unchanged square in `_apply` as an interim step, if immutable/copy semantics remain correct. Add regression tests for aliasing: mutations in one simulated position must not mutate another or the caller's board.
- Remove or gate diagnostic printing and profiling decorators from normal production search if they introduce measurable overhead; preserve useful metrics and developer profiling options.

This phase is a modest improvement and provides a safer stepping stone, not the end-state.

### Phase 2 — Introduce a private compact position and conversions

- Add an internal position type and explicit conversion from/to the existing mapping model.
- Keep board mapping and public dataclasses unchanged. Ensure conversion preserves all piece fields and supports positions constructed by existing tests/callers.
- Add round-trip tests for the standard start position and custom positions, including all `moved` / `special` combinations used by rules.
- Port evaluation and king lookup first, then move generation/attack detection, while temporarily retaining a reference implementation or parity tests for comparison.

### Phase 3 — Make/unmake search and legality filtering

- Implement compact move encoding, reversible state updates, and exact undo records.
- Switch `_legal_moves` and recursive search to in-place make/check/unmake.
- Preserve iterative deepening, alpha-beta behavior, time limits, metrics, move ordering, opening-book behavior, and public return types.
- Add `try/finally` restoration and tests that force early timeout/exception paths.

### Phase 4 — Profile-led refinements

Only after phases 2–3 are correct and benchmarked:

- Add precomputed attack/move geometry and/or bitboards if profiling shows occupancy traversal still dominates.
- Reduce internal `Move`/PV tuple allocations if they are now a significant share of runtime.
- Consider incremental material and other cached state only if benchmarks justify the added invariants.
- Do not add a transposition table or change search strategy as part of this data-structure task unless explicitly scoped separately; those alter search behavior and can confound representation measurements.

## Correctness and compatibility requirements

- The REST endpoints, response keys, enum/string values, board serialization, move notation, and metrics shape remain unchanged.
- `ChessBoard.board` remains usable as the current public dictionary, including assignment in existing tests and server code.
- `ChessEngine.choose_move`, `is_move_valid`, and `is_checkmate` accept the existing public board model and return the same public types.
- Preserve promotion, castling, en-passant, king-safety, checkmate/stalemate, and existing `moved` / `special` behavior.
- Search must not mutate the caller's `ChessBoard` or its `Piece` instances.
- Use parity tests against the current engine over a collection of legal/reachable positions. Compare legal-move sets and check/attack/evaluation results; exact selected moves may differ when ordering or ties differ, so test legality and score semantics separately.
- Run all existing unit/API tests after each phase. Add randomized make/unmake round trips or property-based tests if available.

## Estimated impact

These are engineering estimates, not measured promises; benchmark results from this repository should replace them before/after implementation.

| Change | Expected effect | Confidence |
| --- | --- | --- |
| Reuse unchanged `Piece` instances during interim dictionary copies | Lower allocation and GC overhead; likely modest, roughly 1.1–1.5x node throughput | Medium; aliasing constraints matter |
| 64-cell indexing and integer squares instead of enum-keyed dict lookups | Faster occupancy checks and fewer temporary objects; roughly 1.2–2x for move generation/attack-heavy work | Medium |
| Make/unmake replacing full position copies | Removes a per-child copy proportional to occupied pieces and many `Piece` allocations; roughly 2–5x overall search throughput is plausible | Medium-high; likely the largest single gain |
| Cached king locations and precomputed geometry | Less scanning and coordinate/table work; additional roughly 1.1–1.8x after compact state, depending on position/search mix | Medium |
| Packed internal moves / incremental evaluation | Smaller follow-on gains, perhaps 1.05–1.3x | Low until profiled |
| Combined compact representation + make/unmake + targeted geometry | A plausible initial target is 3–10x more nodes/second; larger gains are possible, but the improvements are not additive and should not be promised before measurement | Low-medium |

At a fixed search time limit, better nodes/second should let the engine complete more depth or search more nodes. Actual playing strength may not improve proportionally: move ordering, evaluation, and search semantics are intentionally held constant by this plan.

## Suggested acceptance criteria

1. All existing tests pass, and new edge-case, compatibility, round-trip, parity, and timeout-restoration tests pass.
2. The REST API's response schema and representative board JSON are unchanged.
3. The caller's board and pieces remain unchanged after engine search.
4. Fixed-position benchmarks show a repeatable improvement in nodes/second with no correctness regressions. Report both the median runtime and node count across multiple runs.
5. Keep the compact representation only if its measured speed and maintainability justify its complexity; do not merge speculative NumPy or bitboard work without evidence.

## Implementation prompt for a later LLM

> Implement the optimization plan in `backlog/optimization.md` for this repository. First inspect the current engine, data model, tests, and REST usage, then establish a reproducible baseline. Preserve the existing public `ChessBoard.board` mapping, `Piece`/`Move`/enum types, REST API response shape, move rules, metrics, and caller-board immutability. Add a private compact 64-square search position with explicit conversion at the engine boundary, then port search and legal-move filtering to reversible make/unmake operations with exact undo records and `try/finally` restoration. Keep all search-only representations private; do not add NumPy unless benchmark evidence demonstrates a benefit. Add tests for conversion round trips, legal-move parity, captures, promotion, castling, en passant, king safety, timeout/exception restoration, and unchanged API output. Run the full suite and the fixed-position benchmarks described in the plan, and report measured before/after nodes per second and runtime. Make changes incrementally and avoid changing search strategy or REST behavior.
