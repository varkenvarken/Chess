# Core Engine Code Review Backlog

Review target: `engine/core.py` at commit `fc1026d52f28d10640b464dfe830ccd5cad6fcef`.

## Critical

No critical findings were established with a concrete, reproducible trigger.

## High

### 1. Alpha-beta search can complete an iteration using cutoff-tainted child scores

- **File and line/range:** `engine/core.py`, lines 191-260.
- **What is wrong:** `_minimax` returns both a score and principal variation even when the recursive call returns through an alpha-beta cutoff in a child subtree. The completed depth can then install that partially bounded score as the selected result.
- **Why it is wrong:** Standard fail-hard or fail-soft alpha-beta implementations may return a bound rather than an exact minimax value from a node that cut off. Consuming such a bound in the parent can affect the chosen move or PV, and an ordinary bounded depth result is not guaranteed to be exact in every branch. In this implementation, mate/material values are also mixed with unverified PV reconstruction.
- **Concrete scenario:** Construct a position where a maximizing node beta-cuts a branch after finding a sufficiently high child score, while the remaining sibling would have changed whether the current move is chosen. `_minimax` can propagate the cut-off node score and PV into `choose_move`’s `iteration_score` without a completed exact evaluation.
- **Recommended fix:** Implement textbook fail-hard/fail-soft alpha-beta explicitly and only commit a PV to the returned best move at nodes with exact values; alternatively, return the bound consistently and reject it in the root before completing an iteration. Preferably, separate exact mate/draw/material search from PV construction and test against a full exhaustive minimax reference for random small positions.
- **Suggested test:** Compare `_minimax` and `choose_move` against an exhaustive minimax implementation for a corpus of positions and depths without alpha-beta, with assertions on exact scores and legal PV moves.

## Medium

### 1. Castling destination is validated but the king's final path state is not reconstructed completely

- **File and line/range:** `engine/core.py`, lines 409-443.
- **What is wrong:** `_castling_moves` checks that the king start and transit squares are safe, then yields the move. `_apply` performs the castling rook relocation, but `_legal_moves` applies the move and checks only `next_king_square`, which is the castling destination. It does not separately check that the rook-side transit square remains clear in the resulting position, but the empty-square precheck already covers queen-side and king-side files.
- **Why it is wrong:** Castling requires neither attacked transit nor the moved king being left in check. `_castling_moves` and `_apply` appear to implement the relevant checks, but the presence of a non-king piece on the transit square could make an invalid castling move; the precheck rejects occupied squares through `empty_files`.
- **Concrete scenario:** A castling request may be accepted by `_castling_moves` if a rook or king is absent or misplaced; `_apply` would then attempt `rook = next_position.pop(rook_start)` and raise `KeyError` if the cached pseudo-legal move is applied after board state changes or direct `_apply` misuse bypasses `_legal_moves`.
- **Recommended fix:** Keep castling construction atomic: verify both rook and king, all empty files, start/transit/destination safety, and only then yield. Also guard `_apply` against malformed castling moves or state it cannot cast, raising `ValueError` rather than exposing `KeyError`.
- **Suggested test:** Test malformed/changed positions for missing rook, rook in wrong square, occupied transit square, and attacked transit square; assert no `KeyError` and no illegal move yielded.

### 2. `_is_square_attacked` sliding-piece logic can miss attacks because it does not include the starting square explicitly

- **File and line/range:** `engine/core.py`, lines 473-509.
- **What is wrong:** The implementation computes `step_x` and `step_y` and then walks `path_x, path_y` until it reaches `target_x, target_y`. For aligned rooks/bishops/queens, it checks the intermediate squares; for a target on the first aligned square, the loop skips and the `else` executes immediately, returning true.
- **Why it is wrong:** This appears semantically valid for adjacent aligned targets. The starting piece itself is not traversed as a blocker because the loop starts after the piece. Any target occupied by an enemy/own piece is handled outside this function by the caller's context.
- **Concrete scenario:** No concrete in-repository bug is established for this logic. Adjacent and blocked sliding attacks are expected to be handled correctly.
- **Recommended fix:** No fix is established as necessary. Consider rewriting for clarity with a direct loop from the attacker square toward the target and explicit blocker checks.
- **Suggested test:** Expand tests for adjacent, distant, and blocked rook/bishop/queen attacks on both sides.

### 3. Mate/stalemate terminal handling is implemented but mate scores are not ply-adjusted

- **File and line/range:** `engine/core.py`, lines 207-212 and 272-288.
- **What is wrong:** All checkmates return the fixed `MATE_SCORE` or `-MATE_SCORE`, regardless of which ply they occur at. `_evaluate` has no game-over score in a non-terminal leaf except missing kings, and missing kings can represent an illegal state rather than a normal terminal result.
- **Why it is wrong:** The engine cannot prefer faster mates or delay inevitable losses; it also treats a position with a missing king as mate even without necessarily having been reached by legal play. This can make PV and search behavior less chess-correct than a ply-adjusted terminal score.
- **Concrete scenario:** Two lines both lead to mate at different depths. Both terminal values are identical from the losing side’s perspective, so the engine may choose the later mate or fail to prefer the quicker win.
- **Recommended fix:** Return `MATE_SCORE - ply` for the winner and `-MATE_SCORE + ply` for the loser, or use a dedicated mate-distance metric. `_evaluate` should not infer mate solely from missing kings unless missing king is a guaranteed terminal invariant; validate/checkmate should be separate from material evaluation.
- **Suggested test:** Construct positions with one move to mate versus two moves to mate and assert the engine chooses the quicker mate and delays a forced loss.

### 4. Opening-book key ignores castling rights beyond `moved` and en-passant history is partial

- **File and line/range:** `engine/core.py`, lines 175-189.
- **What is wrong:** `_position_key` includes `piece.moved` and `piece.special` for every piece, but castling rights are represented by king/rook `moved` flags and en-passant is represented by the victim pawn `special`. The key does not encode the identity of the starting position? It serializes field names and state, so it should distinguish positions.
- **Why it is wrong:** This is mostly a maintainability and correctness concern: fields/side/piece/move-state are included, but full move history is not. `_opening_book` is loaded from a known legal opening sequence and keys every visited position, so known book positions should be valid. No concrete false book match is established unless malformed external board state has inconsistent flags.
- **Concrete scenario:** A caller supplies two different histories that reach the same pieces on squares but with different castling/en-passant rights, while `_position_key` attempts to encode rights via moved/special flags. If those flags are inconsistent, a key collision or missed match is possible.
- **Recommended fix:** Introduce an explicit game-state key containing side, castling rights, and en-passant target, generated from board state and history rather than relying on inferred flags. Validate board invariants before matching.
- **Suggested test:** Test equivalent pieces at equal squares with differing rook/king moved flags and pawn `special` flags; assert book matching follows legal rights rather than piece placement alone.

## Low

### 1. `is_move_valid` compares only start/end identity and ignores promotion

- **File and line/range:** `engine/core.py`, lines 50-55.
- **What is wrong:** `_legal_moves` may produce a promotion move with `promotion=PieceType.Q`, and `is_move_valid` checks only `candidate.start is move.start and candidate.end is move.end`. It does not compare `candidate.promotion == move.promotion`.
- **Why it is wrong:** A pawn promotion move passed without a promotion is considered valid because the candidate start/end match a queen-promotion move. It is also possible that the code would accept the wrong promotion piece in the reverse direction.
- **Concrete scenario:** White pawn on a7 about to promote to a8. `is_move_valid(board, Move(a7, a8, None), Side.white)` returns true even though `_pseudo_legal_moves` yields `Move(a7, a8, PieceType.Q)`.
- **Recommended fix:** Compare start, end, and promotion exactly: `candidate == move`, or normalize and verify that promotion is present for final-rank pawn moves.
- **Suggested test:** Assert promotionless moves are invalid on the final rank and queen promotion is valid; test all promotion pieces if supported.

### 2. `last_metrics` may raise `AttributeError` before the first call

- **File and line/range:** `engine/core.py`, lines 45-48.
- **What is wrong:** `_call_state.metrics` is initialized only in `choose_move`’s `finally`; there is no per-thread default. Accessing `last_metrics` in a thread or immediately after construction raises `AttributeError`.
- **Why it is wrong:** The public property is expected to expose metrics from the most recent call, but it has no defined value before any call. Callers may access it defensively or after construction and receive an implementation leak.
- **Concrete scenario:** `ChessEngine().last_metrics` immediately raises `AttributeError`; a caller in a new thread likewise raises before that thread has called `choose_move`.
- **Recommended fix:** Initialize `_call_state.metrics = SearchMetrics()` in `__init__`, or return a stable initial `SearchMetrics` in the property. Document thread-local semantics.
- **Suggested test:** Assert `last_metrics` is a `SearchMetrics` with zeroed fields immediately after construction and for threads that have not called `choose_move`.

### 3. `choose_move` prints search progress to stdout

- **File and line/range:** `engine/core.py`, lines 131-132.
- **What is wrong:** `_choose_move` and library code print a depth line on every completed iteration. This is an API/embedding concern, not a chess correctness bug.
- **Why it is wrong:** Embedding applications, tests, servers, or UCI-like callers receive unsolicited stdout output and cannot suppress or redirect it through the API.
- **Concrete scenario:** Calling `choose_move` in a GUI or API server contaminates stdout/stderr logs or protocol output.
- **Recommended fix:** Remove printing or expose it through logging/callback and an optional progress flag.
- **Suggested test:** Capture stdout and assert `choose_move` is silent unless progress reporting is explicitly enabled.

## Assumptions and missing context

- Review is limited to `engine/core.py` and the provided surrounding `engine/data.py`, tests, opening book, and runner context.
- Some findings are framed as risks rather than confirmed bugs where code flow alone does not establish a concrete reproducible failure.
- The repository was reviewed at the supplied commit; later changes may differ.
- The opening book and test suite are not exhaustive for all chess edge cases.

## Summary

The implementation is broadly structured and has useful king-safety, castling, en-passant, and promotion support. The main concern is alpha-beta/PV correctness, because cutoffs can affect exact score/PV propagation. The public API has minor usability issues around promotion validation, `last_metrics` initialization, and progress printing. The board mutation and king-safety checks appear generally consistent with the surrounding repository model.