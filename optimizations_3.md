# Optimization Findings 3

## Scope and Method

Analysis performed on 2026-11-26 against the current `engine`, `server`, and `frontend` implementation.

Fresh engine measurements:

- Depth 3 cProfile: 20,494,943 calls in 4.725 seconds across three benchmark positions.
- Depth 4 fixed-position benchmark: 20,757 nodes in a median 2.352 CPU seconds, or 8,826 nodes/CPU-second.
- Depth 4 per-position throughput: 13,027 nodes/CPU-second for the starting position, 8,149 for the developed position, and 15,053 for the rook endgame.
- Opening book disabled so every result uses the search path.

The cProfile result is instrumented and should be used for call-site rankings, while the depth-4 benchmark provides the throughput baseline.

## Hotspots

### 1. Attack detection dominates search cost

**Severity: Critical**

Fresh cProfile data ranks `_search_is_square_attacked` and `_search_legal_moves` together as the main search bottleneck:

| Function | Calls | Self time | Cumulative time |
| --- | ---: | ---: | ---: |
| `_search_is_square_attacked` | 470,324 | 0.881s | 1.226s |
| `_search_legal_moves` | 460,052 | 0.411s | 4.362s |

Most cumulative legal-move cost is the repeated make-move/check-attack/unmake cycle. The attack routine currently decodes piece side/type repeatedly and examines pawn origins, knight/king neighbors, and sliding rays for every candidate king destination.

Primary location: `engine/core.py`, `_search_is_square_attacked` and `_search_legal_moves`.

**Recommendation:** Add an integer occupancy/attack representation behind the private search boundary. A first experiment should use precomputed attack masks and either bitboards or compact 64-bit occupancy masks. Preserve the public board API and verify every existing legality, castling, en-passant, and checkmate test. Benchmark node count and throughput together; a node-count reduction may indicate a behavioral change rather than a faster implementation.

### 2. Make/unmake updates spend more time than evaluation

**Severity: High**

`_search_make_move` is the second-largest direct cost:

| Function | Calls | Self time | Cumulative time |
| --- | ---: | ---: | ---: |
| `_search_make_move` | 471,400 | 0.876s | 1.764s |
| `_search_unmake_move` | 471,400 | 0.133s | 0.133s |
| `_search_append_square` | 440,316 | 0.111s | 0.169s |

The undo object currently captures many fields on every move, including king, epoch, and piece-square state. `_search_make_move` also finds the king's new position by scanning `iter_squares` instead of storing the destination directly. Castling and en-passant are handled correctly, but the common king move is needlessly expensive.

Primary location: `engine/core.py`, `_search_make_move` and `_search_unmake_move`.

**Recommendation:**

1. Set `position.king_squares[king_index] = end` directly when the moved piece is a king. Remove the post-move `next(...)` scan.
2. Measure specialized fast/slow undo paths. Captures, normal moves, and special moves have different mutation needs; an overly large undo object may improve correctness but add avoidable allocation cost.
3. Keep the bounded undo design; do not return to public-board copies until a focused experiment proves it faster.

### 3. Repeated enum decoding and square conversion create measurable scalar overhead

**Severity: Medium**

The profile reports 7,479,716 calls to `_search_piece_side` with 0.426 seconds of self time, plus 1,451,094 enum property calls at 0.323 seconds cumulative, 1,345,024 `_search_piece_type` calls, and 1,419,288 `_search_square` calls.

Primary locations: `_search_piece_side`, `_search_piece_type`, `_search_square`, and enum-backed `Side`/`PieceType` code.

**Recommendation:** Cache integer side and piece masks at hot private-search boundaries. Avoid enum property access in attack checks and pseudo-legal move loops where the compact code already contains enough information. Prefer integer comparisons for the tight inner loops, while retaining enum conversion only at public API boundaries.

### 4. Move generation and recursive minimax repeatedly rebuild candidate lists

**Severity: Medium/High**

`_minimax` is 4.682 seconds cumulative, but this is mostly the work below it rather than a separate self-cost. `_search_pseudo_legal_moves` has 469,364 calls and 0.446 seconds of self time, while legal move filtering creates 460,052 result traversals.

Primary location: `engine/core.py`, `_search_pseudo_legal_moves`, `_search_legal_moves`, `_order_moves`, and `_minimax`.

**Recommendation:**

- Optimize move filtering after attack/make-move primitives are improved; it is a downstream amplification of those costs.
- Replace generic list materialization in `_minimax` where only move iteration is needed, unless a move list is required for ordering or repeated PV work.
- Improve move ordering for captures, promotions, and principal-variation moves before introducing a transposition table.
- Add a transposition table only after a stable position key includes side, castling, and en-passant state. It is a separate search change and can alter node counts, so isolate it behind a benchmark.

### 5. Evaluation is small and should remain secondary

**Severity: Low**

`_search_evaluate` consumed 14728 calls and 0.103 seconds of self time in the profile, far below attack checking and move mutation.

**Recommendation:** Defer piece-square tables and complex positional evaluation until attack and move mutation experiments are complete. Incremental material would add state invariants for low measured benefit today.

## Frontend Hotspots

### 6. The board is rebuilt and rebinds 64 elements during engine polling

**Severity: Medium**

`pollForEngineMove()` polls every 250 ms while the engine is thinking, and `render()` rebuilds the board with `replaceChildren()`, recreates all 64 button elements, and attaches click, dragstart, dragover, and drop listeners.

Primary locations: `frontend/html/javascript/app.js`, `render()`, `renderHistory()`, and `pollForEngineMove()`.

**Recommendation:**

1. Poll by a delayed schedule that only fetches if a move is pending, rather than starting overlapping requests.
2. Reuse the 64 board square elements and update only their piece/selection/last-move attributes.
3. Attach event listeners once at initialization and use delegated events for squares.
4. Rebuild move history only when `move_history` actually changes.

These changes improve interaction responsiveness and reduce DOM churn. They should not alter the backend protocol.

### 7. Clock rendering duplicates elapsed-time calculation and refreshes the whole clock surface each second

**Severity: Low**

The frontend clock has a once-per-second interval and performs elapsed calculations plus DOM text/class updates for both clock sides. It is also queried by `render()`, which calls `syncGameClock()` before board reconstruction.

Primary location: `frontend/html/javascript/app.js`, `renderGameClock()` and `syncGameClock()`.

**Recommendation:** Update only the active clock text each second, and update the active class only when the side changes. When the game is terminal or no game is active, stop the interval or return immediately. A document visibility handler can also prevent stale one-second catch-up from being noticeable after a suspended tab.

### 8. State serialization and game locking are small per request, not primary hotspots

**Severity: Low**

`game_state()` copies the board mapping, move history, and metrics under `game.state_lock`, while engine completion also locks the game briefly. This is proportional to a 32-piece board plus move history and is unlikely to dominate until games or concurrency scale substantially.

Primary location: `server/main.py`, `game_state()` and `process_move()`.

**Recommendation:** Keep the lock scope but only profile server state if request latency grows. If a scale test shows contention, consider a dedicated immutable snapshot or narrow state-update lock, then compare against the current lock implementation.

## Priority Plan

1. **Attack/occupancy prototype:** highest measured engine benefit. Benchmark against the full test suite and fixed-position throughput before adopting.
2. **Fix direct king-move handling and reduce undo overhead:** low-risk make/unmake improvement with a clear code simplification.
3. **Integer-code hot loops:** remove enum/property decoding from attack and piece iteration paths.
4. **Frontend board DOM reuse and stop-on-terminal polling:** removes the largest client-side interaction cost without changing API behavior.
5. **Move ordering and transposition table:** after the representation and mutation work, because these can change search depth/node counts and need controlled comparisons.

## Validation Gates

For engine changes, require:

- `pytest -q` passes.
- Existing check, checkmate, castling, en-passant, promotion, and opening-book tests remain identical.
- Depth-4 benchmark throughput improves on at least the developed and endgame positions without a behavior-only node-count discrepancy.
- Re-profile at depth 3 and confirm attack detection and legal-move filtering are no longer the dominant direct costs.

For frontend changes, validate:

- A new game starts with both clocks at zero.
- The active clock advances once per second.
- The clock switches on each turn and stops at terminal state.
- No duplicate engine-poll requests or stale game updates occur after starting a new game.
- JavaScript syntax and browser interaction checks pass.
