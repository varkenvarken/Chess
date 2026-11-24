import pytest

from engine.data import ChessBoard, Field, Game, Move, Piece, PieceType, Side


@pytest.mark.parametrize(
	("notation", "start", "end", "promotion"),
	[
		("e2e4", Field.e2, Field.e4, None),
		("a7a8q", Field.a7, Field.a8, PieceType.Q),
		("A7A8K", Field.a7, Field.a8, PieceType.k),
	],
)
def test_move_from_string_parses_uci(notation, start, end, promotion):
	assert Move.from_string(notation) == Move(start, end, promotion)


@pytest.mark.parametrize("notation", ["", "e2e", "i2e4", "e2e9", "e2e4x"])
def test_move_from_string_rejects_malformed_uci(notation):
	with pytest.raises(ValueError):
		Move.from_string(notation)


def test_start_creates_independent_standard_positions():
	board = ChessBoard()
	board.start()
	first_piece = board[Field.e2]
	assert len(board.board) == 32

	board.start()

	assert board[Field.e2] is not first_piece
	assert board[Field.e2] == Piece(Side.white, PieceType.P)
	assert board[Field.e4] is None


def test_board_apply_tracks_double_step_and_resets_other_special_flags(started_board):
	started_board[Field.a7].special = True

	started_board.apply(Move.from_string("e2e4"))

	assert started_board[Field.e2] is None
	assert started_board[Field.e4] == Piece(Side.white, PieceType.P, moved=True, special=True)
	assert started_board[Field.a7].special is False


def test_board_apply_handles_en_passant():
	board = ChessBoard()
	board.board = {
		Field.e1: Piece(Side.white, PieceType.K),
		Field.e8: Piece(Side.black, PieceType.K),
		Field.e4: Piece(Side.white, PieceType.P, moved=True, special=True),
		Field.d4: Piece(Side.black, PieceType.P, moved=True),
	}

	board.apply(Move.from_string("d4e3"))

	assert Field.e4 not in board.board
	assert board[Field.e3] == Piece(Side.black, PieceType.P, moved=True)


def test_board_apply_handles_castling():
	board = ChessBoard()
	board.board = {
		Field.e1: Piece(Side.white, PieceType.K),
		Field.h1: Piece(Side.white, PieceType.R),
		Field.e8: Piece(Side.black, PieceType.K),
	}

	board.apply(Move.from_string("e1g1"))

	assert board[Field.g1] == Piece(Side.white, PieceType.K, moved=True, special=True)
	assert board[Field.f1] == Piece(Side.white, PieceType.R, moved=True)
	assert Field.e1 not in board.board
	assert Field.h1 not in board.board


def test_board_apply_promotes_a_pawn():
	board = ChessBoard()
	board.board = {
		Field.e1: Piece(Side.white, PieceType.K),
		Field.e8: Piece(Side.black, PieceType.K),
		Field.a7: Piece(Side.white, PieceType.P),
	}

	board.apply(Move.from_string("a7a8q"))

	assert board[Field.a8] == Piece(Side.white, PieceType.Q, moved=True)
	assert Field.a7 not in board.board


def test_game_starts_in_white_to_move():
	game = Game(player_side=Side.black, max_depth=2, time_limit=0.5)

	assert len(game.board.board) == 32
	assert game.player_side is Side.black
	assert game.side_to_move is Side.white
	assert game.max_depth == 2
	assert game.time_limit == 0.5
	assert game.move_history == []
	assert game.last_machine_move_metrics is None
	assert game.engine_thinking is False
