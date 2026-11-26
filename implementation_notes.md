# Search Engine Implementation Notes

This document describes the search implementation in `engine/core.py`. The public board and move models remain in `engine/data.py`; compact state is private to search.

## Public Boundary and Search Entry

`ChessEngine.choose_move()` validates the requested depth and time limit, then converts `ChessBoard.board` from its public `dict[Field, Piece]` representation to `_SearchPosition`. The conversion copies values into compact integers, so search does not mutate the caller's board or its `Piece` instances. The returned move remains the public `Move` dataclass.

The opening book is looked up against the original dictionary position using `_position_key()`. Book construction and the public `is_move_valid()` / `is_checkmate()` paths also retain the dictionary-based reference routines. The compact path is used by `choose_move()` and its recursive search.

## Compact Position

Squares use rank-major integer indices: `rank * 8 + file`, from 0 through 63. `cells[square] == 0` means empty. Occupied cells use an integer code with a three-bit piece identifier, one side bit, and one `moved` bit. `PieceType` values map to private numeric identifiers; white/black and moved state are bit flags.

The compatibility-relevant `special` state is stored separately. `special_epochs[square] == special_epoch` means that square currently has `special=True`. Each move advances `special_epoch`, invalidating previous special flags without scanning all pieces. A double-step pawn or castling king is marked with the new epoch. En passant checks both the victim's moved bit and its current special marker.

`piece_squares` keeps the public dictionary's insertion order. Removing a piece marks its slot with `-1`, while `square_indices` maps an occupied square back to its slot. A quiet move appends its destination, matching dictionary insertion behavior; a capture reuses the captured piece's slot. This retains move-generation ordering and tie-breaking while avoiding list shifts for ordinary removals.

`king_squares` caches the first white and black king found during conversion. It is updated when the cached king moves and restored by undo. Conversion deliberately preserves first-king behavior for custom positions that contain more than one king of a side.

## Move Generation and Legality

`_search_pseudo_legal_moves()` iterates active piece slots and dispatches by piece type:

- Pawns move one square forward, may make an unmoved start-rank double-step, capture diagonally, and use the repository's moved-plus-special en-passant rule. Reaching the final rank creates a queen promotion, matching the current engine.
- `PieceType.k` is the knight. Knights and kings use fixed step offsets.
- Rooks, bishops, and queens walk their permitted directions until the board edge or first occupied square.
- Kings may generate castling when the king and rook are unmoved, intervening squares are empty, and the king is not currently in check. The transit square is checked after a temporary move; ordinary legality filtering checks the destination.

`_search_legal_moves()` filters pseudo-legal moves by temporarily applying each move, testing the cached king square against `_search_is_square_attacked()`, then unmaking the move.

## Phase 4 Precomputed Geometry

`engine/core.py` now builds immutable geometry tables at module load:

- Knight and king step targets for every square.
- Rook and bishop rays for every square.
- Pawn attack origins for both sides.

Private move generation uses the knight, king, rook, and bishop tables instead of repeatedly applying bounds checks and coordinate offsets. `_search_is_square_attacked()` is target-centric: it inspects nearby pawn, knight, and king origins, then walks only the four rook rays and four bishop rays from the target square. The first occupied square terminates each ray, preserving blocker behavior. The public dictionary-based `_is_square_attacked()` uses the same geometry tables for parity.

The public `Move`, `Piece`, `ChessBoard`, and REST representations remain unchanged. Precomputation is private implementation state and introduces no public packed move values.

The public dictionary implementation remains alongside the compact implementation as a correctness reference. Tests compare legal-move sets, check state, attacks on all board squares, and material evaluation across standard and custom positions.

## Make and Unmake

`_search_make_move()` handles quiet moves, captures, pawn double-steps, en passant, castling, and promotion. It updates only the changed cells, active-piece slots, square indices, king cache, and special-state metadata. `_SearchUndo` records the prior values for those bounded fields; it does not copy the full board or piece list.

`_search_unmake_move()` restores those saved values and truncates any appended slots. Search calls make/unmake inside `try/finally` blocks both when filtering legal moves and around recursive minimax calls. Thus timeout exceptions or other failures unwind the position before propagating.

## Search and Scoring

The engine uses iterative deepening from depth 1 through the requested maximum. It keeps the best move from the last completed iteration if the deadline interrupts a later one. At each iteration, the principal variation from the prior completed depth is passed to `_order_moves()` so its first move is searched first.

`_minimax()` alternates sides with alpha-beta pruning: black maximizes the material score and white minimizes it. It generates legal moves before the depth-zero check, allowing terminal positions to be scored as checkmate or stalemate. `_search_evaluate()` returns material balance, with the existing mate scores when a king is absent. `SearchMetrics` records evaluated positions, deepest reached ply, and elapsed time. The deadline is checked at each recursive node and before root moves.

## Tests and Benchmark

`tests/test_core.py` checks conversion round trips, parity with the dictionary reference, special-move application and undo, caller-board immutability, and restoration when recursion raises. The compact and public implementations now share target-centric geometry, and the parity suite checks every square for both attacking sides across standard and custom positions.

`scripts/benchmark_search.py` searches fixed positions with the opening book disabled and reports nodes, CPU time, wall time, and nodes per CPU-second. Exact selected moves can differ when equal scores have different ordering; legality and evaluation parity are the stronger invariants.

For the 2026-11-26 Phase 4 result, the repository depth-4, five-repeat benchmark evaluated 20,757 nodes at a median 9,586 nodes/CPU-second, compared with the recorded pre-geometry baseline of 4,508 nodes/CPU-second. The node count stayed unchanged. Core validation passed 27 tests, and the full suite passed 52 tests with 1 benchmark test skipped.
