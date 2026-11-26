# Code Review Findings

## Critical

No critical findings found.

## High

No high findings found.

## Medium

### 1. Promotion search only considers queens

- **Exact location:** [engine/core.py](engine/core.py#L418-L423), [engine/core.py](engine/core.py#L460-L470), [engine/core.py](engine/core.py#L1198-L1200)
- **What is wrong:** Pawn forward and capture moves reaching the final rank are converted to queen promotions only. The compact and reference move generators do not produce rook, bishop, or knight promotions.
- **Why it is wrong:** Underpromotion can be the only move that avoids stalemate or checkmate, or is tactically better than queen promotion. By excluding these moves, `choose_move` cannot find legal optimal moves and may instead make a queen promotion that loses material or stalemates the opponent.
- **Concrete scenario:** With a white pawn on `a7`, kings on `a1` and `h8`, and no other pieces, `a7a8q` is generated but `a7a8r`, `a7a8b`, and `a7a8k` are absent. In positions where a queen would be check or stalemate but a knight or rook would be legal and preferable, the engine chooses only among incorrect candidates.
- **Recommended fix:** Generate all four promotion types in both pseudo/legal move generators and in compact and public move application. Make promotion-piece choice part of move identity in move-list comparisons and tests.
- **Suggested test:** Add a position whose correct best move is a knight or rook underpromotion and assert `_search_legal_moves` and `_legal_moves` contain all four promotions, and that `choose_move` selects the expected piece when search is deterministic.

### 2. Stalemate and repeated-position draws are not reported

- **Exact location:** [engine/core.py](engine/core.py#L213-L290), [engine/core.py](engine/core.py#L777-L798), [server/main.py](server/main.py#L70-L89)
- **What is wrong:** The engine only recognizes checkmate. `play_engine_move` treats every `choose_move` result of `None` as checkmate only when `_is_in_check` is true; otherwise it leaves the game active. The search and board state contain no repetition or fifty-move tracking.
- **Why it is wrong:** A player or engine turn with no legal moves but no check is stalemate. In that case `engine_thinking` is cleared but `side_to_move` and `player_side` remain unchanged, so the API continues polling or offering moves on a finished game. The repository does not model other standard draw endings either.
- **Concrete scenario:** Construct a black king at `h8`, white king at `f7`, and white queen at `g6`. It is stalemate with no legal black move; `choose_move` returns `None`, but `play_engine_move` adds no result and leaves the game active.
- **Recommended fix:** Distinguish checkmate, stalemate, repetition, and other terminal conditions explicitly. End the game with a draw result or terminal state, clear engine-thinking state, and prevent further player moves. If repetition and fifty-move rules are intentionally out of scope, document that and expose a simple stalemate terminal state at minimum.
- **Suggested test:** Add API and engine tests for the black and white stalemate positions; verify no move is appended, a draw result is recorded, and subsequent player moves return a terminal-game response rather than `409 It is not the player's turn` or a legal-move error.

## Low

### 3. `ChessBoard.is_legal` is a placeholder that always accepts moves

- **Exact location:** [engine/data.py](engine/data.py#L206-L208)
- **What is wrong:** `ChessBoard.is_legal` always returns `True` and does not validate the move against board occupancy or king safety.
- **Why is it wrong:** Callers can reasonably use this public method for legality checks and receive a false positive. Although the API uses `ChessEngine.is_move_valid` instead, the method's implementation contradicts its name and doc contract.
- **Concrete scenario:** `ChessBoard` in the starting position, call `board.is_legal(Move.from_string("e2e5"))`; it returns `True` even though the pawn cannot move three ranks.
- **Recommended fix:** Either implement `is_legal` by delegating to the engine rules, or remove/deprecate the method if it is intentionally absent. Avoid constructing a circular dependency by keeping legality validation on `ChessEngine` and making the board API explicitly state that it only applies moves.
- **Suggested test:** Add a test asserting `is_legal` rejects pawn over-movement and an own-piece capture, and accepts a normal opening move.

## Assumptions and Missing Context

- The review assumed `k`/`q`/`r`/`b` are the intended promotion notation values because the frontend and tests use `k` for knight.
- No external chess library or reference engine was available or added as a dependency.
- Threefold repetition and fifty-move draw rules are not implemented and were treated as missing-context scope, except where the repository already identifies stale mate/repetition work as TODO.
- The suite passes 52 tests with 1 benchmark test skipped. Existing tests cover basic pins, castling, en passant, promotions, checkmate, compact/reference parity, and API turn handling.

## Summary

The engine and API are generally coherent and the current suite passes. The main correctness gaps are incomplete promotion generation, missing terminal draw handling, and a misleading placeholder legality API that would accept arbitrary moves.
