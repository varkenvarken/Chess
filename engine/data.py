from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from copy import copy
from threading import RLock
from typing import Tuple


class PieceType(str, Enum):
    """Identify a chess piece type."""

    P = "P"
    R = "R"
    B = "B"
    k = "k"
    K = "K"
    Q = "Q"

class Side(str, Enum):
    """Identify either side in a chess game."""

    white = "WHITE"
    black = "BLACK"

class Field(Tuple[int, int], Enum):
    """Identify a board square and its file and rank coordinates."""

    a1 = 0, 0
    a2 = 0,1
    a3 = 0,2
    a4 = 0,3
    a5 = 0,4
    a6 = 0,5
    a7 = 0,6
    a8 = 0,7
    b1 = 1,0
    b2 = 1,1
    b3 = 1,2
    b4 = 1,3
    b5 = 1,4
    b6 = 1,5
    b7 = 1,6
    b8 = 1,7
    c1 = 2,0
    c2 = 2,1
    c3 = 2,2
    c4 = 2,3
    c5 = 2,4
    c6 = 2,5
    c7 = 2,6
    c8 = 2,7
    d1 = 3,0
    d2 = 3,1
    d3 = 3,2
    d4 = 3,3
    d5 = 3,4
    d6 = 3,5
    d7 = 3,6
    d8 = 3,7
    e1 = 4,0
    e2 = 4,1
    e3 = 4,2
    e4 = 4,3
    e5 = 4,4
    e6 = 4,5
    e7 = 4,6
    e8 = 4,7
    f1 = 5,0
    f2 = 5,1
    f3 = 5,2
    f4 = 5,3
    f5 = 5,4
    f6 = 5,5
    f7 = 5,6
    f8 = 5,7
    g1 = 6,0
    g2 = 6,1
    g3 = 6,2
    g4 = 6,3
    g5 = 6,4
    g6 = 6,5
    g7 = 6,6
    g8 = 6,7
    h1 = 7,0
    h2 = 7,1
    h3 = 7,2
    h4 = 7,3
    h5 = 7,4
    h6 = 7,5
    h7 = 7,6
    h8 = 7,7

@dataclass(slots=True)
class Piece:
    """Describe a chess piece and its state on the board."""

    side:Side
    piece:PieceType
    moved: bool = False
    special: bool = False  # True if a pawn that made the initial two steps, or a king that performed a castling move

startpositions:dict[Field, Piece] = {
    Field.a2: Piece(Side.white, PieceType.P),
    Field.b2: Piece(Side.white, PieceType.P),
    Field.c2: Piece(Side.white, PieceType.P),
    Field.d2: Piece(Side.white, PieceType.P),
    Field.e2: Piece(Side.white, PieceType.P),
    Field.f2: Piece(Side.white, PieceType.P),
    Field.g2: Piece(Side.white, PieceType.P),
    Field.h2: Piece(Side.white, PieceType.P),
    Field.a1: Piece(Side.white, PieceType.R),
    Field.b1: Piece(Side.white, PieceType.k),
    Field.c1: Piece(Side.white, PieceType.B),
    Field.d1: Piece(Side.white, PieceType.Q),
    Field.e1: Piece(Side.white, PieceType.K),
    Field.f1: Piece(Side.white, PieceType.B),
    Field.g1: Piece(Side.white, PieceType.k),
    Field.h1: Piece(Side.white, PieceType.R),
    Field.a7: Piece(Side.black, PieceType.P),
    Field.b7: Piece(Side.black, PieceType.P),
    Field.c7: Piece(Side.black, PieceType.P),
    Field.d7: Piece(Side.black, PieceType.P),
    Field.e7: Piece(Side.black, PieceType.P),
    Field.f7: Piece(Side.black, PieceType.P),
    Field.g7: Piece(Side.black, PieceType.P),
    Field.h7: Piece(Side.black, PieceType.P),
    Field.a8: Piece(Side.black, PieceType.R),
    Field.b8: Piece(Side.black, PieceType.k),
    Field.c8: Piece(Side.black, PieceType.B),
    Field.d8: Piece(Side.black, PieceType.Q),
    Field.e8: Piece(Side.black, PieceType.K),
    Field.f8: Piece(Side.black, PieceType.B),
    Field.g8: Piece(Side.black, PieceType.k),
    Field.h8: Piece(Side.black, PieceType.R),
}

@dataclass
class Move:
    """Describe a move from one board field to another."""

    start: Field
    end: Field
    promotion: PieceType | None = None

    @classmethod
    def is_well_formed(cls, move: str) -> bool:
        """Check whether text follows the supported Universal Chess Interface notation."""
        chars = len(move)
        if chars > 5:
            raise ValueError(f"Move string too long {move}")
        if chars < 4:
            raise ValueError(f"Move string too short {move}")
        move = move.lower()
        if move[0] not in "abcdefgh":
            raise ValueError(f"Illegal start file {move}")
        if move[2] not in "abcdefgh":
            raise ValueError(f"Illegal end file {move}")
        if move[1] not in "12345678":
            raise ValueError(f"Illegal start rank {move}")
        if move[3] not in "12345678":
            raise ValueError(f"Illegal end rank {move}")
        if chars == 5 and move[4] not in "rkbq":
            raise ValueError(f"Illegal promotion piece {move}")
        return True

    @classmethod
    def from_string(cls, move: str) -> Move:
        """Create a move from Universal Chess Interface notation."""
        if Move.is_well_formed(move):
            promotion_types = {"r": PieceType.R, "k": PieceType.k, "b": PieceType.B, "q": PieceType.Q}
            promotion = promotion_types[move[4].lower()] if len(move) == 5 else None
            return Move(start=Field[move[:2].lower()], end=Field[move[2:4].lower()], promotion=promotion)
        raise ValueError(f"Invalid notation {move}")


@dataclass
class SearchMetrics:
    """Summarize the search performed for the latest engine move."""

    time_seconds: float = 0.0
    positions_evaluated: int = 0
    max_depth: int = 0
        
class ChessBoard:
    """Store the pieces occupying chessboard fields and apply basic board moves."""

    def __init__(self) -> None:
        """Initialize an empty board."""
        self.board:dict[Field,Piece] = {}

    def start(self) -> None:
        """Reset the board to the standard starting position."""
        self.board.clear()
        for field,piece in startpositions.items():
            self.board[field] = copy(piece)

    def __setitem__(self, field: Field, piece: Piece) -> None:
        """Place a piece on a board field."""
        self.board[field] = piece

    def __getitem__(self, field: Field) -> Piece | None:
        """Return the piece on a board field, if one occupies it."""
        return self.board.get(field)

    def is_legal(self, move: Move) -> bool:
        """Report the placeholder legal-move result for the board API."""
        return True

    def apply(self, move: Move) -> None:
        """Apply a move and update piece state, captures, and castling."""
        piece = self.board.pop(move.start)
        is_castling = piece.piece is PieceType.K and abs(move.end.value[0] - move.start.value[0]) == 2
        is_pawn_double_step = (
            piece.piece is PieceType.P
            and move.start.value[0] == move.end.value[0]
            and abs(move.end.value[1] - move.start.value[1]) == 2
        )
        en_passant_victim = Field((move.end.value[0], move.start.value[1]))
        victim = self.board.get(en_passant_victim)
        is_en_passant = (
            piece.piece is PieceType.P
            and move.start.value[0] != move.end.value[0]
            and move.end not in self.board
            and victim is not None
            and victim.piece is PieceType.P
            and victim.side is not piece.side
            and victim.special
        )
        for remaining_piece in self.board.values():
            remaining_piece.special = False
        piece.moved = True
        piece.special = is_castling or is_pawn_double_step
        if move.promotion is not None:
            piece.piece = move.promotion
        if is_en_passant:
            self.board.pop(en_passant_victim)
        self.board[move.end] = piece
        if is_castling:
            rank = move.start.value[1]
            king_side = move.end.value[0] > move.start.value[0]
            rook_start = Field((7 if king_side else 0, rank))
            rook_end = Field((5 if king_side else 3, rank))
            rook = self.board.pop(rook_start)
            rook.moved = True
            rook.special = False
            self.board[rook_end] = rook

    
class Game:
    """Track game settings, board state, move history, and engine status."""

    def __init__(
        self,
        player_side: Side = Side.white,
        max_depth: int = 3,
        time_limit: float = 1.0,
    ) -> None:
        """Initialize a game with the requested side and search settings."""
        self.board = ChessBoard()
        self.board.start()
        self.player_side = player_side
        self.max_depth = max_depth
        self.time_limit = time_limit
        self.side_to_move = Side.white 
        self.move_history: list[str] = []
        self.last_machine_move_metrics: SearchMetrics | None = None
        self.engine_thinking = False
        self.terminal_result: str | None = None
        self.state_lock = RLock()