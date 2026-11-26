import pytest

from engine.core import ChessEngine
from engine.data import ChessBoard, Field, Move, Piece, PieceType, Side


@pytest.mark.parametrize(
	("kwargs", "message"),
	[
		({"max_depth": 0}, "max_depth"),
		({"time_limit": 0}, "time_limit"),
	],
)
def test_engine_rejects_invalid_limits(kwargs, message):
	with pytest.raises(ValueError, match=message):
		ChessEngine(**kwargs)


def test_choose_move_rejects_invalid_per_call_limits(started_board):
	engine = ChessEngine()

	with pytest.raises(ValueError, match="max_depth"):
		engine.choose_move(started_board, max_depth=0)
	with pytest.raises(ValueError, match="time_limit"):
		engine.choose_move(started_board, time_limit=0)


def test_opening_book_selects_random_legal_moves(started_board, monkeypatch):
	engine = ChessEngine()
	monkeypatch.setattr("engine.core.choice", lambda moves: moves[0])

	first_move = engine.choose_move(started_board, Side.white)

	assert first_move in (
		Move.from_string("e2e4"),
		Move.from_string("d2d4"),
	)

	started_board.apply(Move.from_string("e2e4"))
	reply = engine.choose_move(started_board, Side.black)

	assert reply in (
		Move.from_string("e7e5"),
		Move.from_string("c7c5"),
		Move.from_string("e7e6"),
	)
	assert engine.last_metrics.positions_evaluated == 0


def test_position_key_includes_side_to_move_and_piece_state(started_board):
	engine = ChessEngine()
	white_to_move = engine._position_key(started_board.board, Side.white)
	black_to_move = engine._position_key(started_board.board, Side.black)

	assert white_to_move != black_to_move
	started_board.board[Field.e2].moved = True
	assert white_to_move != engine._position_key(started_board.board, Side.white)


def test_search_position_round_trips_starting_board(started_board):
	engine = ChessEngine(use_opening_book=False)
	position = engine._to_search_position(started_board.board)

	assert len(position.cells) == 64
	assert engine._from_search_position(position) == started_board.board


def test_search_position_round_trips_piece_types_and_flags():
	engine = ChessEngine(use_opening_book=False)
	piece_types = tuple(PieceType)
	flag_states = ((False, False), (False, True), (True, False), (True, True))
	position = {
		list(Field)[index]: Piece(
			Side.white if index % 2 == 0 else Side.black,
			piece_type,
			moved=moved,
			special=special,
		)
		for index, (piece_type, (moved, special)) in enumerate(
			(piece_type, flags) for piece_type in piece_types for flags in flag_states
		)
	}

	compact_position = engine._to_search_position(position)

	assert engine._from_search_position(compact_position) == position
	assert compact_position.king_squares == [
		next(
			field.value[1] * 8 + field.value[0]
			for field, piece in position.items()
			if piece.side is side and piece.piece is PieceType.K
		)
		for side in (Side.white, Side.black)
	]


def test_compact_search_matches_dictionary_reference():
	engine = ChessEngine(use_opening_book=False)
	starting_board = ChessBoard()
	starting_board.start()
	pinned = {
		Field.e1: Piece(Side.white, PieceType.K),
		Field.e2: Piece(Side.white, PieceType.R),
		Field.e8: Piece(Side.black, PieceType.R),
		Field.a8: Piece(Side.black, PieceType.K),
	}
	en_passant = {
		Field.a1: Piece(Side.white, PieceType.K),
		Field.h8: Piece(Side.black, PieceType.K),
		Field.e5: Piece(Side.white, PieceType.P),
		Field.d5: Piece(Side.black, PieceType.P, moved=True, special=True),
	}
	castling = {
		Field.e1: Piece(Side.white, PieceType.K),
		Field.h1: Piece(Side.white, PieceType.R),
		Field.e8: Piece(Side.black, PieceType.K),
	}
	promotion = {
		Field.a1: Piece(Side.white, PieceType.K),
		Field.h8: Piece(Side.black, PieceType.K),
		Field.b7: Piece(Side.white, PieceType.P),
		Field.a8: Piece(Side.black, PieceType.R),
	}
	positions = [
		(starting_board.board, Side.white),
		(pinned, Side.white),
		(en_passant, Side.white),
		(castling, Side.white),
		(promotion, Side.white),
		({Field.e1: Piece(Side.white, PieceType.K)}, Side.black),
	]

	for board, side in positions:
		compact = engine._to_search_position(board)
		reference_moves = {
			(move.start, move.end, move.promotion)
			for move in engine._legal_moves(board, side)
		}
		compact_moves = {
			(move.start, move.end, move.promotion)
			for move in engine._search_legal_moves(compact, side)
		}

		assert compact_moves == reference_moves
		assert engine._search_evaluate(compact) == engine._evaluate(board)
		for checked_side in Side:
			assert engine._search_is_in_check(compact, checked_side) == engine._is_in_check(
				board, checked_side
			)
			for square in Field:
				index = square.value[1] * 8 + square.value[0]
				for attacking_side in Side:
					assert engine._search_is_square_attacked(
						compact, index, attacking_side
					) == engine._is_square_attacked(board, square, attacking_side)


def test_starting_position_has_20_legal_moves_and_validates_moves(started_board):
	engine = ChessEngine()

	assert len(list(engine._legal_moves(started_board.board, Side.white))) == 20
	assert engine.is_move_valid(started_board, Move.from_string("e2e4"), Side.white)
	assert not engine.is_move_valid(started_board, Move.from_string("e2e5"), Side.white)


def test_legal_moves_do_not_leave_the_king_in_check():
	engine = ChessEngine()
	board = ChessBoard()
	board.board = {
		Field.e1: Piece(Side.white, PieceType.K),
		Field.e2: Piece(Side.white, PieceType.R),
		Field.e8: Piece(Side.black, PieceType.R),
		Field.a8: Piece(Side.black, PieceType.K),
	}

	assert not engine.is_move_valid(board, Move.from_string("e2d2"), Side.white)


def test_is_checkmate_distinguishes_checkmate_from_stalemate():
	engine = ChessEngine()
	checkmate = ChessBoard()
	checkmate.board = {
		Field.h8: Piece(Side.black, PieceType.K),
		Field.f6: Piece(Side.white, PieceType.K),
		Field.g7: Piece(Side.white, PieceType.Q),
	}
	stalemate = ChessBoard()
	stalemate.board = {
		Field.h8: Piece(Side.black, PieceType.K),
		Field.f7: Piece(Side.white, PieceType.K),
		Field.g6: Piece(Side.white, PieceType.Q),
	}

	assert engine.is_checkmate(checkmate, Side.black)
	assert not engine.is_checkmate(stalemate, Side.black)
	assert not engine.is_checkmate(ChessBoard(), Side.black)


def test_square_attack_detects_a_clear_line_and_respects_blockers():
	engine = ChessEngine()
	position = {
		Field.e1: Piece(Side.white, PieceType.K),
		Field.e2: Piece(Side.white, PieceType.P),
		Field.e8: Piece(Side.black, PieceType.R),
		Field.a8: Piece(Side.black, PieceType.K),
	}

	assert not engine._is_square_attacked(position, Field.e1, Side.black)
	del position[Field.e2]
	assert engine._is_square_attacked(position, Field.e1, Side.black)
	assert engine._is_in_check(position, Side.white)


def test_evaluate_returns_material_balance_and_mate_scores():
	engine = ChessEngine()
	position = {
		Field.e1: Piece(Side.white, PieceType.K),
		Field.e8: Piece(Side.black, PieceType.K),
		Field.a2: Piece(Side.white, PieceType.P),
		Field.a8: Piece(Side.black, PieceType.Q),
	}

	assert engine._evaluate(position) == 8
	assert engine._evaluate({Field.e1: Piece(Side.white, PieceType.K)}) == -engine.MATE_SCORE
	assert engine._evaluate({Field.e8: Piece(Side.black, PieceType.K)}) == engine.MATE_SCORE


def test_apply_copies_position_and_marks_pawn_double_step(started_board):
	engine = ChessEngine()

	next_position = engine._apply(started_board.board, Move.from_string("e2e4"))

	assert Field.e2 in started_board.board
	assert Field.e4 not in started_board.board
	assert next_position[Field.e4] == Piece(Side.white, PieceType.P, moved=True, special=True)
	assert Field.e2 not in next_position


@pytest.mark.parametrize(
	("position", "notation"),
	[
		pytest.param(
			{
				Field.e1: Piece(Side.white, PieceType.K),
				Field.e8: Piece(Side.black, PieceType.K),
				Field.e2: Piece(Side.white, PieceType.P),
			},
			"e2e4",
			id="pawn-double-step",
		),
		pytest.param(
			{
				Field.e1: Piece(Side.white, PieceType.K),
				Field.h8: Piece(Side.black, PieceType.K),
				Field.a1: Piece(Side.white, PieceType.R),
				Field.a8: Piece(Side.black, PieceType.P),
			},
			"a1a8",
			id="capture",
		),
		pytest.param(
			{
				Field.a1: Piece(Side.white, PieceType.K),
				Field.h8: Piece(Side.black, PieceType.K),
				Field.e5: Piece(Side.white, PieceType.P),
				Field.d5: Piece(Side.black, PieceType.P, moved=True, special=True),
			},
			"e5d6",
			id="en-passant",
		),
		pytest.param(
			{
				Field.e1: Piece(Side.white, PieceType.K),
				Field.h1: Piece(Side.white, PieceType.R),
				Field.e8: Piece(Side.black, PieceType.K),
			},
			"e1g1",
			id="castling",
		),
		pytest.param(
			{
				Field.a1: Piece(Side.white, PieceType.K),
				Field.h8: Piece(Side.black, PieceType.K),
				Field.b7: Piece(Side.white, PieceType.P),
			},
			"b7b8q",
			id="promotion",
		),
	],
)
def test_make_unmake_matches_apply_and_restores_position(position, notation):
	engine = ChessEngine(use_opening_book=False)
	working_position = engine._copy_position(position)
	original_items = tuple(working_position.items())
	original_states = {
		id(piece): (piece.piece, piece.moved, piece.special)
		for piece in working_position.values()
	}
	move = Move.from_string(notation)
	expected_position = engine._apply(working_position, move)

	undo = engine._make_move(working_position, move)

	assert working_position == expected_position
	engine._unmake_move(working_position, undo)

	assert tuple(working_position.items()) == original_items
	for field, piece in original_items:
		assert working_position[field] is piece
		assert (piece.piece, piece.moved, piece.special) == original_states[id(piece)]


def test_compact_move_application_matches_reference_and_unmakes():
	engine = ChessEngine(use_opening_book=False)
	cases = [
		(
			{
				Field.e1: Piece(Side.white, PieceType.K),
				Field.e8: Piece(Side.black, PieceType.K),
				Field.e2: Piece(Side.white, PieceType.P),
			},
			"e2e4",
		),
		(
			{
				Field.e1: Piece(Side.white, PieceType.K),
				Field.h8: Piece(Side.black, PieceType.K),
				Field.a1: Piece(Side.white, PieceType.R),
				Field.a8: Piece(Side.black, PieceType.P),
			},
			"a1a8",
		),
		(
			{
				Field.a1: Piece(Side.white, PieceType.K),
				Field.h8: Piece(Side.black, PieceType.K),
				Field.e5: Piece(Side.white, PieceType.P),
				Field.d5: Piece(Side.black, PieceType.P, moved=True, special=True),
			},
			"e5d6",
		),
		(
			{
				Field.e1: Piece(Side.white, PieceType.K),
				Field.h1: Piece(Side.white, PieceType.R),
				Field.e8: Piece(Side.black, PieceType.K),
			},
			"e1g1",
		),
		(
			{
				Field.a1: Piece(Side.white, PieceType.K),
				Field.h8: Piece(Side.black, PieceType.K),
				Field.b7: Piece(Side.white, PieceType.P),
			},
			"b7b8q",
		),
	]

	for board, notation in cases:
		compact = engine._to_search_position(board)
		original_state = (
			compact.cells.copy(),
			compact.piece_squares.copy(),
			compact.square_indices.copy(),
			compact.king_squares.copy(),
			compact.special_epoch,
			compact.special_epochs.copy(),
		)
		move = Move.from_string(notation)
		expected = engine._apply(board, move)

		undo = engine._search_make_move(compact, move)
		assert engine._from_search_position(compact) == expected
		engine._search_unmake_move(compact, undo)

		assert (
			compact.cells,
			compact.piece_squares,
			compact.square_indices,
			compact.king_squares,
			compact.special_epoch,
			compact.special_epochs,
		) == original_state


def test_search_restores_position_when_recursive_search_raises(started_board, monkeypatch):
	class CapturingEngine(ChessEngine):
		def _to_search_position(self, position):
			self.search_position = super()._to_search_position(position)
			return self.search_position

	engine = CapturingEngine(max_depth=2, time_limit=5, use_opening_book=False)
	checks = 0

	def fail_in_recursive_search(deadline):
		nonlocal checks
		checks += 1
		if checks == 2:
			raise RuntimeError("forced search failure")

	monkeypatch.setattr(engine, "_check_time", fail_in_recursive_search)
	original_position = tuple(
		(field, piece.side, piece.piece, piece.moved, piece.special)
		for field, piece in started_board.board.items()
	)

	with pytest.raises(RuntimeError, match="forced search failure"):
		engine.choose_move(started_board, Side.white)

	assert tuple(
		(field, piece.side, piece.piece, piece.moved, piece.special)
		for field, piece in engine._from_search_position(engine.search_position).items()
	) == original_position


def test_legal_moves_include_en_passant():
	engine = ChessEngine()
	position = {
		Field.a1: Piece(Side.white, PieceType.K),
		Field.h8: Piece(Side.black, PieceType.K),
		Field.e5: Piece(Side.white, PieceType.P),
		Field.d5: Piece(Side.black, PieceType.P, moved=True, special=True),
	}

	assert Move.from_string("e5d6") in list(engine._legal_moves(position, Side.white))


def test_legal_moves_include_castling_when_clear_and_safe():
	engine = ChessEngine()
	position = {
		Field.e1: Piece(Side.white, PieceType.K),
		Field.h1: Piece(Side.white, PieceType.R),
		Field.e8: Piece(Side.black, PieceType.K),
	}

	assert Move.from_string("e1g1") in list(engine._legal_moves(position, Side.white))


def test_pawn_promotion_move_generates_four_choices():
	engine = ChessEngine()

	promotions = {move.promotion for move in engine._move(Field.a7, 0, 7, 7)}
	assert promotions == {PieceType.Q, PieceType.R, PieceType.B, PieceType.k}


def test_pawn_promotion_generates_all_piece_choices():
	engine = ChessEngine(use_opening_book=False)
	position = {
		Field.a1: Piece(Side.white, PieceType.K),
		Field.h8: Piece(Side.black, PieceType.K),
		Field.a7: Piece(Side.white, PieceType.P),
	}

	promotions = {
		move.promotion
		for move in engine._search_legal_moves(engine._to_search_position(position), Side.white)
		if move.start == Field.a7 and move.end == Field.a8
	}
	reference_promotions = {
		move.promotion
		for move in engine._legal_moves(position, Side.white)
		if move.start == Field.a7 and move.end == Field.a8
	}
	assert promotions == {PieceType.Q, PieceType.R, PieceType.B, PieceType.k}
	assert reference_promotions == promotions


def test_inside_checks_board_boundaries():
	engine = ChessEngine()

	assert engine._inside(0, 0)
	assert engine._inside(7, 7)
	assert not engine._inside(-1, 0)
	assert not engine._inside(8, 7)


def test_choose_move_reports_each_completed_depth_and_reuses_prior_move(started_board, capsys):
	class RecordingEngine(ChessEngine):
		def __init__(self):
			super().__init__(max_depth=2, time_limit=5)
			self.preferred_moves: list[Move | None] = []

		def _order_moves(self, moves: list[Move], preferred_move: Move | None) -> list[Move]:
			self.preferred_moves.append(preferred_move)
			return super()._order_moves(moves, preferred_move)

	engine = RecordingEngine()
	engine._opening_book.clear()
	move = engine.choose_move(started_board, Side.white)
	lines = capsys.readouterr().out.splitlines()

	assert [line.split(":", 1)[0] for line in lines] == ["Depth 1", "Depth 2"]
	first_iteration_move = Move.from_string(lines[0].split(": ", 1)[1])
	assert engine.preferred_moves[0] is None
	assert engine.preferred_moves[1] == first_iteration_move
	assert move == Move.from_string(lines[-1].split(": ", 1)[1])
	assert engine.last_metrics.max_depth == 2
	assert engine.last_metrics.positions_evaluated > 0
	assert engine.last_metrics.time_seconds >= 0


def test_choose_move_returns_none_when_side_has_no_legal_moves(capsys):
	engine = ChessEngine()

	assert engine.choose_move(ChessBoard(), Side.white) is None
	assert capsys.readouterr().out == ""
	assert engine.last_metrics.positions_evaluated == 0
