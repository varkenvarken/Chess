from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from random import choice
from threading import Event, local
from time import monotonic
from typing import Callable

from engine.data import ChessBoard, Field, Move, Piece, PieceType, SearchMetrics, Side

from line_profiler import profile

class _SearchTimeout(Exception):
	"""Signal that the configured search deadline has been reached."""

	pass


@dataclass(slots=True)
class _MoveUndo:
	"""Capture public-board state needed to reverse one reference move."""

	position: dict[Field, Piece]
	piece: Piece
	piece_state: tuple[PieceType, bool, bool]
	rook: Piece | None
	rook_state: tuple[PieceType, bool, bool] | None
	special_pieces: tuple[Piece, ...]


@dataclass(slots=True)
class _SearchPosition:
	"""Store the compact board state used by the search implementation."""

	cells: list[int]
	piece_squares: list[int]
	square_indices: list[int]
	king_squares: list[int]
	special_epoch: int
	# A square's special flag is active only when its saved epoch matches this one.
	special_epochs: list[int]
	occupied_masks: list[int]
	piece_masks: list[int]

	def iter_squares(self) -> Iterator[int]:
		"""Yield occupied squares while preserving board move-generation order."""
		# Tombstones preserve dictionary order without shifting later entries on capture.
		for square in self.piece_squares:
			if square >= 0:
				yield square


@dataclass(slots=True)
class _SearchUndo:
	"""Capture compact-board state needed to reverse one search move."""

	start: int
	end: int
	start_index: int
	end_index: int
	start_code: int
	end_code: int
	victim_square: int
	victim_index: int
	victim_code: int
	rook_start: int
	rook_index: int
	rook_code: int
	rook_end: int
	rook_end_code: int
	piece_squares_length: int
	king_index: int
	king_square: int
	special_epoch: int
	start_special: int
	end_special: int
	victim_special: int
	rook_special: int
	rook_end_special: int


@dataclass(slots=True)
class _SearchUndoNormal:
	"""Capture state for ordinary moves and captures."""

	start: int
	end: int
	start_index: int
	end_index: int
	start_code: int
	end_code: int
	piece_squares_length: int
	king_index: int
	king_square: int
	special_epoch: int
	start_special: int
	end_special: int


def _build_step_table(steps: tuple[tuple[int, int], ...]) -> tuple[tuple[int, ...], ...]:
	"""Build valid knight- or king-style targets for every board square."""
	table: list[tuple[int, ...]] = []
	for square in range(64):
		x, y = square % 8, square // 8
		targets = []
		for dx, dy in steps:
			target_x, target_y = x + dx, y + dy
			if 0 <= target_x < 8 and 0 <= target_y < 8:
				targets.append(target_y * 8 + target_x)
		table.append(tuple(targets))
	return tuple(table)


def _build_ray_table(directions: tuple[tuple[int, int], ...]) -> tuple[tuple[tuple[int, ...], ...], ...]:
	"""Build sliding-piece rays for every square and direction."""
	table: list[tuple[tuple[int, ...], ...]] = []
	for square in range(64):
		x, y = square % 8, square // 8
		square_rays = []
		for dx, dy in directions:
			ray = []
			target_x, target_y = x + dx, y + dy
			while 0 <= target_x < 8 and 0 <= target_y < 8:
				ray.append(target_y * 8 + target_x)
				target_x += dx
				target_y += dy
			square_rays.append(tuple(ray))
		table.append(tuple(square_rays))
	return tuple(table)


def _build_pawn_origin_table() -> tuple[tuple[tuple[int, ...], ...], tuple[tuple[int, ...], ...]]:
	"""Build pawn attack origins for both sides on every board square."""
	white_table: list[tuple[int, ...]] = []
	black_table: list[tuple[int, ...]] = []
	for square in range(64):
		x, y = square % 8, square // 8
		white_origins = tuple(
			(y - 1) * 8 + origin_x
			for origin_x in (x - 1, x + 1)
			if 0 <= origin_x < 8 and 0 <= y - 1 < 8
		)
		black_origins = tuple(
			(y + 1) * 8 + origin_x
			for origin_x in (x - 1, x + 1)
			if 0 <= origin_x < 8 and 0 <= y + 1 < 8
		)
		white_table.append(white_origins)
		black_table.append(black_origins)
	return tuple(white_table), tuple(black_table)


def _build_attack_mask_table(target_table: tuple[tuple[int, ...], ...]) -> tuple[int, ...]:
	"""Build 64-bit attack masks from precomputed target tables."""
	return tuple(
		sum(1 << target for target in targets)
		for targets in target_table
	)


def _build_pawn_attack_mask_table() -> tuple[tuple[int, ...], tuple[int, ...]]:
	"""Build pawn attack masks for white and black on every board square."""
	white_masks: list[int] = []
	black_masks: list[int] = []
	for square in range(64):
		x, y = square % 8, square // 8
		white_targets = (
			(y - 1) * 8 + target_x
			for target_x in (x - 1, x + 1)
			if 0 <= target_x < 8 and y - 1 >= 0
		)
		black_targets = (
			(y + 1) * 8 + target_x
			for target_x in (x - 1, x + 1)
			if 0 <= target_x < 8 and y + 1 < 8
		)
		white_masks.append(sum(1 << target for target in white_targets))
		black_masks.append(sum(1 << target for target in black_targets))
	return tuple(white_masks), tuple(black_masks)


_KNIGHT_STEPS = ((1, 2), (2, 1), (2, -1), (1, -2), (-1, -2), (-2, -1), (-2, 1), (-1, 2))
_KING_STEPS = ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))
_ROOK_DIRECTIONS = ((1, 0), (-1, 0), (0, 1), (0, -1))
_BISHOP_DIRECTIONS = ((1, 1), (1, -1), (-1, 1), (-1, -1))
_KNIGHT_TARGETS_BY_SQUARE = _build_step_table(_KNIGHT_STEPS)
_KING_TARGETS_BY_SQUARE = _build_step_table(_KING_STEPS)
_ROOK_RAYS_BY_SQUARE = _build_ray_table(_ROOK_DIRECTIONS)
_BISHOP_RAYS_BY_SQUARE = _build_ray_table(_BISHOP_DIRECTIONS)
_PAWN_ATTACK_ORIGINS = _build_pawn_origin_table()
_KNIGHT_ATTACK_MASKS = _build_attack_mask_table(_KNIGHT_TARGETS_BY_SQUARE)
_KING_ATTACK_MASKS = _build_attack_mask_table(_KING_TARGETS_BY_SQUARE)
_PAWN_ATTACK_MASKS = _build_pawn_attack_mask_table()


class ChessEngine:
	"""Material-only minimax engine with iterative deepening and alpha-beta pruning."""

	KING_VALUE = 10_000
	MATE_SCORE = 100_000
	PIECE_VALUES = {
		PieceType.P: 1,
		PieceType.k: 3,
		PieceType.B: 3,
		PieceType.R: 5,
		PieceType.Q: 9,
		PieceType.K: KING_VALUE,
	}
	PROMOTION_TYPES = (PieceType.Q, PieceType.R, PieceType.B, PieceType.k)
	_KNIGHT_STEPS = ((1, 2), (2, 1), (2, -1), (1, -2), (-1, -2), (-2, -1), (-2, 1), (-1, 2))
	_KING_STEPS = ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))
	_ROOK_DIRECTIONS = ((1, 0), (-1, 0), (0, 1), (0, -1))
	_BISHOP_DIRECTIONS = ((1, 1), (1, -1), (-1, 1), (-1, -1))
	_PIECE_CODES = {
		PieceType.P: 1,
		PieceType.R: 2,
		PieceType.B: 3,
		PieceType.k: 4,
		PieceType.K: 5,
		PieceType.Q: 6,
	}
	_PIECE_VALUE_BY_CODE = (1, 5, 3, 3, 10_000, 9)
	_CODE_PIECES = {code: piece for piece, code in _PIECE_CODES.items()}
	_PIECE_MASK = 0b000111
	_BLACK_MASK = 0b001000
	_MOVED_MASK = 0b010000
	_FIELDS_BY_SQUARE = tuple(Field((square % 8, square // 8)) for square in range(64))

	def __init__(
		self,
		max_depth: int = 3,
		time_limit: float = 1.0,
		*,
		use_opening_book: bool = True,
	) -> None:
		"""Initialize search limits and opening-book behavior."""
		if max_depth < 1:
			raise ValueError("max_depth must be at least 1")
		if time_limit <= 0:
			raise ValueError("time_limit must be greater than 0")
		self.max_depth = max_depth
		self.time_limit = time_limit
		self._call_state = local()
		self._opening_book = self._load_opening_book() if use_opening_book else {}

	@property
	def last_metrics(self) -> SearchMetrics:
		"""Metrics recorded by the most recent choose_move call on this thread."""
		return self._call_state.metrics

	def is_move_valid(self, board: ChessBoard, move: Move, side: Side) -> bool:
		"""Check piece movement and occupancy, without checking king safety."""
		return any(
			candidate.start is move.start and candidate.end is move.end
			for candidate in self._legal_moves(board.board, side)
		)

	def is_checkmate(self, board: ChessBoard, side: Side) -> bool:
		"""Check whether the side has no legal move while its king is attacked."""
		position = board.board
		if not any(
			piece.side is side and piece.piece is PieceType.K for piece in position.values()
		):
			return False
		return self._is_in_check(position, side) and next(self._legal_moves(position, side), None) is None

	def is_stalemate(self, board: ChessBoard, side: Side) -> bool:
		"""Check whether the side has no legal move while its king is safe."""
		position = board.board
		if not any(
			piece.side is side and piece.piece is PieceType.K for piece in position.values()
		):
			return False
		return not self._is_in_check(position, side) and next(self._legal_moves(position, side), None) is None

	def choose_move(
		self,
		board: ChessBoard,
		side: Side = Side.black,
		*,
		max_depth: int | None = None,
		time_limit: float | None = None,
		stop_event: Event | None = None,
		progress_callback: Callable[[int, Move, int, SearchMetrics], None] | None = None,
		search_moves: tuple[Move, ...] | None = None,
		use_opening_book: bool = True,
	) -> Move | None:
		"""Return the best move found before the configured search limits."""
		search_max_depth = self.max_depth if max_depth is None else max_depth
		search_time_limit = self.time_limit if time_limit is None else time_limit
		if search_max_depth < 1:
			raise ValueError("max_depth must be at least 1")
		if search_time_limit <= 0:
			raise ValueError("time_limit must be greater than 0")

		started_at = monotonic()
		metrics = SearchMetrics()
		self._call_state.stop_event = stop_event
		try:
			# Search mutates this compact copy, never the public board or its pieces.
			position = self._to_search_position(board.board)
			moves = list(self._search_legal_moves(position, side))
			if search_moves is not None:
				moves = [move for move in moves if move in search_moves]
			if not moves:
				return None
			book_moves = (
				self._opening_book.get(self._position_key(board.board, side), [])
				if use_opening_book
				else []
			)
			available_book_moves = [move for move in book_moves if move in moves]
			if available_book_moves:
				return choice(available_book_moves)

			deadline = monotonic() + search_time_limit
			best_move = moves[0]
			principal_variation: tuple[Move, ...] = ()
			maximizing = side is Side.black
			next_side = Side.white if maximizing else Side.black
			for depth in range(1, search_max_depth + 1):
				iteration_pv: tuple[Move, ...] = ()
				iteration_score = float("-inf") if maximizing else float("inf")
				alpha = float("-inf")
				beta = float("inf")
				try:
					preferred_move = principal_variation[0] if principal_variation else None
					for move in self._order_moves(moves, preferred_move):
						self._check_time(deadline)
						undo = self._search_make_move(position, move)
						try:
							score, child_pv = self._minimax(
								position,
								next_side,
								depth - 1,
								alpha,
								beta,
								deadline,
								metrics,
								1,
								principal_variation,
							)
						finally:
							self._search_unmake_move(position, undo)
						if (maximizing and score > iteration_score) or (
							not maximizing and score < iteration_score
						):
							iteration_score = score
							iteration_pv = (move, *child_pv)
						if maximizing:
							alpha = max(alpha, iteration_score)
						else:
							beta = min(beta, iteration_score)
					if iteration_pv:
						principal_variation = iteration_pv
						best_move = principal_variation[0]
					metrics.time_seconds = monotonic() - started_at
					if progress_callback is None:
						promotion = best_move.promotion.value.lower() if best_move.promotion is not None else ""
						print(f"Depth {depth}: {best_move.start.name}{best_move.end.name}{promotion}")
					else:
						progress_callback(depth, best_move, int(iteration_score), metrics)
				except _SearchTimeout:
					break
			return best_move
		finally:
			metrics.time_seconds = monotonic() - started_at
			self._call_state.metrics = metrics
			self._call_state.stop_event = None

	def _load_opening_book(self) -> dict[tuple[object, ...], list[Move]]:
		"""Load and validate the opening-book moves from the bundled text file."""
		opening_book: dict[tuple[object, ...], list[Move]] = {}
		book_path = Path(__file__).with_name("opening_book.txt")
		with book_path.open(encoding="utf-8") as book_file:
			for line_number, line in enumerate(book_file, start=1):
				line = line.strip()
				if not line or line.startswith("#"):
					continue
				opening, separator, notation = line.partition(":")
				moves = notation.split()
				if not separator or not opening.strip() or not moves:
					raise ValueError(f"Invalid opening book entry on line {line_number}")

				board = ChessBoard()
				board.start()
				side = Side.white
				for move_notation in moves:
					try:
						move = Move.from_string(move_notation)
					except (KeyError, ValueError) as error:
						raise ValueError(
							f"Invalid move {move_notation!r} in opening book line {line_number}"
						) from error
					position_key = self._position_key(board.board, side)
					if move not in self._legal_moves(board.board, side):
						raise ValueError(
							f"Illegal move {move_notation!r} in opening book line {line_number}"
						)
					book_moves = opening_book.setdefault(position_key, [])
					if move not in book_moves:
						book_moves.append(move)
					board.apply(move)
					side = Side.black if side is Side.white else Side.white
		return opening_book

	@staticmethod
	def _position_key(position: dict[Field, Piece], side: Side) -> tuple[object, ...]:
		"""Create the dictionary-position key used to look up opening-book moves."""
		pieces = tuple(
			sorted(
				(
					field.name,
					piece.side.value,
					piece.piece.value,
					piece.moved,
					piece.special,
				)
				for field, piece in position.items()
			)
		)
		return side.value, pieces

	@classmethod
	def _to_search_position(cls, position: dict[Field, Piece]) -> _SearchPosition:
		"""Convert a public board dictionary into compact search state."""
		cells = [0] * 64
		piece_squares: list[int] = []
		square_indices = [-1] * 64
		king_squares = [-1, -1]
		special_epochs = [0] * 64
		occupied_masks = [0, 0]
		piece_masks = [0] * 12
		for field, piece in position.items():
			x, y = field.value
			square = y * 8 + x
			code = cls._PIECE_CODES[piece.piece]
			if piece.side is Side.black:
				code |= cls._BLACK_MASK
			if piece.moved:
				code |= cls._MOVED_MASK
			cells[square] = code
			side_index = 1 if piece.side is Side.black else 0
			occupied_masks[side_index] |= 1 << square
			piece_masks[side_index * 6 + (code & cls._PIECE_MASK) - 1] |= 1 << square
			# Retain public mapping order so search keeps its existing move-order tie breaks.
			square_indices[square] = len(piece_squares)
			piece_squares.append(square)
			if piece.special:
				special_epochs[square] = 1
			if piece.piece is PieceType.K:
				king_index = 0 if piece.side is Side.white else 1
				if king_squares[king_index] == -1:
					king_squares[king_index] = square
		return _SearchPosition(
			cells,
			piece_squares,
			square_indices,
			king_squares,
			1,
			special_epochs,
			occupied_masks,
			piece_masks,
		)

	@classmethod
	def _from_search_position(cls, position: _SearchPosition) -> dict[Field, Piece]:
		"""Convert compact search state back into public board pieces."""
		board: dict[Field, Piece] = {}
		for square in position.iter_squares():
			code = position.cells[square]
			if not code:
				continue
			board[cls._FIELDS_BY_SQUARE[square]] = Piece(
				Side.black if code & cls._BLACK_MASK else Side.white,
				cls._CODE_PIECES[code & cls._PIECE_MASK],
				moved=bool(code & cls._MOVED_MASK),
				special=position.special_epochs[square] == position.special_epoch,
			)
		return board

	@staticmethod
	def _search_is_special(position: _SearchPosition, square: int) -> bool:
		"""Check whether a square carries the current special-move marker."""
		return position.special_epochs[square] == position.special_epoch

	@classmethod
	def _search_move(cls, start: int, x: int, y: int, final_rank: int) -> Iterator[Move]:
		"""Create compact moves, including every piece on the final rank."""
		end = cls._FIELDS_BY_SQUARE[y * 8 + x]
		if y == final_rank:
			for promotion in cls.PROMOTION_TYPES:
				yield Move(cls._FIELDS_BY_SQUARE[start], end, promotion)
		else:
			yield Move(cls._FIELDS_BY_SQUARE[start], end)

	def _search_legal_moves(self, position: _SearchPosition, side: Side) -> Iterator[Move]:
		"""Yield compact pseudo-legal moves that leave the moving side's king safe."""
		king_index = 0 if side is Side.white else 1
		king_square = position.king_squares[king_index]
		if king_square < 0:
			return

		attacking_side = Side.white if side is Side.black else Side.black
		for move in self._search_pseudo_legal_moves(position, side):
			undo = self._search_make_move(position, move)
			try:
				end_x, end_y = move.end.value
				end_square = end_y * 8 + end_x
				start_x, start_y = move.start.value
				next_king_square = end_square if start_y * 8 + start_x == king_square else king_square
				is_attacked = self._search_is_square_attacked(position, next_king_square, attacking_side)
			finally:
				# Restore before the generator yields or propagates an exception.
				self._search_unmake_move(position, undo)
			if not is_attacked:
				yield move

	def _search_pseudo_legal_moves(self, position: _SearchPosition, side: Side) -> Iterator[Move]:
		"""Yield movement candidates from a compact position without king-safety filtering."""
		side_index = 0 if side is Side.white else 1
		for start in position.iter_squares():
			piece_code = position.cells[start]
			if not piece_code or ((piece_code & self._BLACK_MASK) != 0) != (side_index == 1):
				continue
			x, y = start % 8, start // 8
			piece_type_code = piece_code & self._PIECE_MASK

			if piece_type_code == self._PIECE_CODES[PieceType.P]:
				direction = 1 if side is Side.white else -1
				start_rank = 1 if side is Side.white else 6
				final_rank = 7 if side is Side.white else 0
				forward_y = y + direction
				if 0 <= forward_y < 8 and position.cells[forward_y * 8 + x] == 0:
					yield from self._search_move(start, x, forward_y, final_rank)
					double_y = y + 2 * direction
					if y == start_rank and not piece_code & self._MOVED_MASK and position.cells[double_y * 8 + x] == 0:
						yield Move(self._FIELDS_BY_SQUARE[start], Field((x, double_y)))
				for target_x in (x - 1, x + 1):
					if not 0 <= target_x < 8 or not 0 <= forward_y < 8:
						continue
					target_square = forward_y * 8 + target_x
					target = position.cells[target_square]
					if target and ((target & self._BLACK_MASK) != 0) != (side_index == 1) and (target & self._PIECE_MASK) != self._PIECE_CODES[PieceType.K]:
						yield from self._search_move(start, target_x, forward_y, final_rank)
					elif y == (4 if side is Side.white else 3):
						victim = position.cells[y * 8 + target_x]
						if (
							victim
							and ((victim & self._BLACK_MASK) != 0) != (side_index == 1)
							and (victim & self._PIECE_MASK) == self._PIECE_CODES[PieceType.P]
							and victim & self._MOVED_MASK
							and self._search_is_special(position, y * 8 + target_x)
						):
							yield Move(self._FIELDS_BY_SQUARE[start], self._FIELDS_BY_SQUARE[target_square])
				continue

			if piece_type_code == self._PIECE_CODES[PieceType.k]:
				for target_square in _KNIGHT_TARGETS_BY_SQUARE[start]:
					target = position.cells[target_square]
					if not target or (((target & self._BLACK_MASK) != 0) != (side_index == 1) and (target & self._PIECE_MASK) != self._PIECE_CODES[PieceType.K]):
						yield Move(self._FIELDS_BY_SQUARE[start], self._FIELDS_BY_SQUARE[target_square])
				continue

			if piece_type_code == self._PIECE_CODES[PieceType.K]:
				for target_square in _KING_TARGETS_BY_SQUARE[start]:
					target = position.cells[target_square]
					if not target or (((target & self._BLACK_MASK) != 0) != (side_index == 1) and (target & self._PIECE_MASK) != self._PIECE_CODES[PieceType.K]):
						yield Move(self._FIELDS_BY_SQUARE[start], self._FIELDS_BY_SQUARE[target_square])
				yield from self._search_castling_moves(position, side, start, piece_code)
				continue

			if piece_type_code in (self._PIECE_CODES[PieceType.R], self._PIECE_CODES[PieceType.Q]):
				for ray in _ROOK_RAYS_BY_SQUARE[start]:
					for target_square in ray:
						target = position.cells[target_square]
						if not target:
							yield Move(self._FIELDS_BY_SQUARE[start], self._FIELDS_BY_SQUARE[target_square])
						else:
							if ((target & self._BLACK_MASK) != 0) != (side_index == 1) and (target & self._PIECE_MASK) != self._PIECE_CODES[PieceType.K]:
								yield Move(self._FIELDS_BY_SQUARE[start], self._FIELDS_BY_SQUARE[target_square])
							break
			if piece_type_code in (self._PIECE_CODES[PieceType.B], self._PIECE_CODES[PieceType.Q]):
				for ray in _BISHOP_RAYS_BY_SQUARE[start]:
					for target_square in ray:
						target = position.cells[target_square]
						if not target:
							yield Move(self._FIELDS_BY_SQUARE[start], self._FIELDS_BY_SQUARE[target_square])
						else:
							if ((target & self._BLACK_MASK) != 0) != (side_index == 1) and (target & self._PIECE_MASK) != self._PIECE_CODES[PieceType.K]:
								yield Move(self._FIELDS_BY_SQUARE[start], self._FIELDS_BY_SQUARE[target_square])
							break

	def _search_castling_moves(
		self,
		position: _SearchPosition,
		side: Side,
		king_start: int,
		king_code: int,
	) -> Iterator[Move]:
		"""Yield castling moves whose king and transit squares are safe."""
		side_index = 0 if side is Side.white else 1
		home_rank = 0 if side is Side.white else 7
		if king_code & self._MOVED_MASK or king_start != home_rank * 8 + 4:
			return

		attacking_side = Side.white if side is Side.black else Side.black
		if self._search_is_square_attacked(position, king_start, attacking_side):
			return

		for king_side in (True, False):
			rook_start = home_rank * 8 + (7 if king_side else 0)
			rook_code = position.cells[rook_start]
			if (
				not rook_code
				or ((rook_code & self._BLACK_MASK) != 0) != (side_index == 1)
				or (rook_code & self._PIECE_MASK) != self._PIECE_CODES[PieceType.R]
				or rook_code & self._MOVED_MASK
			):
				continue

			empty_files = (5, 6) if king_side else (1, 2, 3)
			if any(position.cells[home_rank * 8 + file_index] for file_index in empty_files):
				continue

			transit_square = home_rank * 8 + (5 if king_side else 3)
			transit_move = Move(
				self._FIELDS_BY_SQUARE[king_start],
				self._FIELDS_BY_SQUARE[transit_square],
			)
			undo = self._search_make_move(position, transit_move)
			try:
				if self._search_is_square_attacked(position, transit_square, attacking_side):
					continue
			finally:
				self._search_unmake_move(position, undo)

			destination = home_rank * 8 + (6 if king_side else 2)
			yield Move(self._FIELDS_BY_SQUARE[king_start], self._FIELDS_BY_SQUARE[destination])

	def _search_step_move(
		self,
		position: _SearchPosition,
		side: Side,
		start: int,
		x: int,
		y: int,
	) -> Iterator[Move]:
		"""Yield a one-square compact move when its destination is legal."""
		if not 0 <= x < 8 or not 0 <= y < 8:
			return
		target_square = y * 8 + x
		target = position.cells[target_square]
		side_index = 0 if side is Side.white else 1
		if not target or (((target & self._BLACK_MASK) != 0) != (side_index == 1) and (target & self._PIECE_MASK) != self._PIECE_CODES[PieceType.K]):
			yield Move(self._FIELDS_BY_SQUARE[start], self._FIELDS_BY_SQUARE[target_square])

	@profile
	def _search_is_square_attacked(
		self,
		position: _SearchPosition,
		square: int,
		by_side: Side,
	) -> bool:
		"""Check whether a compact square is attacked by the specified side."""
		side_index = 0 if by_side is Side.white else 1

		if _PAWN_ATTACK_MASKS[side_index][square] & position.piece_masks[side_index * 6]:
			return True

		if _KNIGHT_ATTACK_MASKS[square] & position.piece_masks[side_index * 6 + 3]:
			return True

		if _KING_ATTACK_MASKS[square] & position.piece_masks[side_index * 6 + 4]:
			return True

		for ray in _ROOK_RAYS_BY_SQUARE[square]:
			for origin in ray:
				code = position.cells[origin]
				if code:
					piece = code & self._PIECE_MASK
					if (
						((code & self._BLACK_MASK) != 0) == (side_index == 1)
						and piece in (self._PIECE_CODES[PieceType.R], self._PIECE_CODES[PieceType.Q])
					):
						return True
					break

		for ray in _BISHOP_RAYS_BY_SQUARE[square]:
			for origin in ray:
				code = position.cells[origin]
				if code:
					piece = code & self._PIECE_MASK
					if (
						((code & self._BLACK_MASK) != 0) == (side_index == 1)
						and piece in (self._PIECE_CODES[PieceType.B], self._PIECE_CODES[PieceType.Q])
					):
						return True
					break
		return False

	def _search_is_in_check(self, position: _SearchPosition, side: Side) -> bool:
		"""Check whether the specified side's king is attacked in compact state."""
		king_square = position.king_squares[0 if side is Side.white else 1]
		if king_square < 0:
			return True
		attacking_side = Side.white if side is Side.black else Side.black
		return self._search_is_square_attacked(position, king_square, attacking_side)

	def _search_evaluate(self, position: _SearchPosition) -> int:
		"""Score compact board material and missing-kings terminal states."""
		if position.king_squares[1] < 0:
			return -self.MATE_SCORE
		if position.king_squares[0] < 0:
			return self.MATE_SCORE

		score = 0
		for square in position.iter_squares():
			code = position.cells[square]
			value = self._PIECE_VALUE_BY_CODE[(code & self._PIECE_MASK) - 1]
			score += value if code & self._BLACK_MASK else -value
		return score

	def _search_make_move(
		self,
		position: _SearchPosition,
		move: Move,
	) -> _SearchUndo | _SearchUndoNormal:
		"""Apply a move to compact state and retain enough state to reverse it."""
		start_x, start_y = move.start.value
		end_x, end_y = move.end.value
		start = start_y * 8 + start_x
		end = end_y * 8 + end_x
		piece_code = position.cells[start]
		piece_type_code = piece_code & self._PIECE_MASK
		is_castling = piece_type_code == self._PIECE_CODES[PieceType.K] and abs(end_x - start_x) == 2
		is_pawn_double_step = (
			piece_type_code == self._PIECE_CODES[PieceType.P] and start_x == end_x and abs(end_y - start_y) == 2
		)
		is_capture = position.cells[end] != 0
		is_en_passant = piece_type_code == self._PIECE_CODES[PieceType.P] and start_x != end_x and position.cells[end] == 0
		victim_square = start_y * 8 + end_x if is_en_passant else -1
		king_side = end_x > start_x
		rook_start = start_y * 8 + (7 if king_side else 0) if is_castling else -1
		rook_end = start_y * 8 + (5 if king_side else 3) if is_castling else -1
		rook_code = position.cells[rook_start] if is_castling else 0
		start_index = position.square_indices[start]
		end_index = position.square_indices[end]
		victim_index = position.square_indices[victim_square] if is_en_passant else -1
		rook_index = position.square_indices[rook_start] if is_castling else -1
		king_index = (
			1 if piece_code & self._BLACK_MASK else 0
		) if piece_type_code == self._PIECE_CODES[PieceType.K] else -1
		king_square = position.king_squares[king_index] if king_index >= 0 else -1
		# Capture only the bounded state this move can change, not the full position.
		if is_castling or is_en_passant:
			undo = _SearchUndo(
				start,
				end,
				start_index,
				end_index,
				position.cells[start],
				position.cells[end],
				victim_square,
				victim_index,
				position.cells[victim_square] if is_en_passant else 0,
				rook_start,
				rook_index,
				rook_code,
				rook_end,
				position.cells[rook_end] if is_castling else 0,
				len(position.piece_squares),
				king_index,
				king_square,
				position.special_epoch,
				position.special_epochs[start],
				position.special_epochs[end],
				position.special_epochs[victim_square] if is_en_passant else 0,
				position.special_epochs[rook_start] if is_castling else 0,
				position.special_epochs[rook_end] if is_castling else 0,
			)
		else:
			undo = _SearchUndoNormal(
				start,
				end,
				start_index,
				end_index,
				position.cells[start],
				position.cells[end],
				len(position.piece_squares),
				king_index,
				king_square,
				position.special_epoch,
				position.special_epochs[start],
				position.special_epochs[end],
			)
		# A new epoch expires every previous special marker without scanning the board.
		position.special_epoch += 1

		piece_code |= self._MOVED_MASK
		if move.promotion is not None:
			piece_code = (piece_code & ~self._PIECE_MASK) | self._PIECE_CODES[move.promotion]

		start_side_index = 1 if piece_code & self._BLACK_MASK else 0
		start_bit = 1 << start
		position.occupied_masks[start_side_index] &= ~start_bit
		position.piece_masks[
			start_side_index * 6 + (piece_code & self._PIECE_MASK) - 1
		] &= ~start_bit
		position.cells[start] = 0
		position.special_epochs[start] = 0
		self._search_remove_square(position, start)
		if is_en_passant:
			victim_code = position.cells[victim_square]
			victim_side_index = 1 if victim_code & self._BLACK_MASK else 0
			victim_bit = 1 << victim_square
			position.occupied_masks[victim_side_index] &= ~victim_bit
			position.piece_masks[
				victim_side_index * 6 + (victim_code & self._PIECE_MASK) - 1
			] &= ~victim_bit
			position.cells[victim_square] = 0
			position.special_epochs[victim_square] = 0
			self._search_remove_square(position, victim_square)
		if is_capture:
			end_code = position.cells[end]
			end_side_index = 1 if end_code & self._BLACK_MASK else 0
			end_bit = 1 << end
			position.occupied_masks[end_side_index] &= ~end_bit
			position.piece_masks[
				end_side_index * 6 + (end_code & self._PIECE_MASK) - 1
			] &= ~end_bit
		position.cells[end] = piece_code
		end_side_index = 1 if piece_code & self._BLACK_MASK else 0
		end_bit = 1 << end
		position.occupied_masks[end_side_index] |= end_bit
		position.piece_masks[
			end_side_index * 6 + (piece_code & self._PIECE_MASK) - 1
		] |= end_bit
		position.special_epochs[end] = (
			position.special_epoch if is_castling or is_pawn_double_step else 0
		)
		if not is_capture:
			self._search_append_square(position, end)

		if is_castling:
			rook_side_index = 1 if rook_code & self._BLACK_MASK else 0
			rook_start_bit = 1 << rook_start
			position.occupied_masks[rook_side_index] &= ~rook_start_bit
			position.piece_masks[
				rook_side_index * 6 + (rook_code & self._PIECE_MASK) - 1
			] &= ~rook_start_bit
			position.cells[rook_start] = 0
			position.special_epochs[rook_start] = 0
			self._search_remove_square(position, rook_start)
			moved_rook_code = rook_code | self._MOVED_MASK
			position.cells[rook_end] = moved_rook_code
			rook_end_bit = 1 << rook_end
			position.occupied_masks[rook_side_index] |= rook_end_bit
			position.piece_masks[
				rook_side_index * 6 + (moved_rook_code & self._PIECE_MASK) - 1
			] |= rook_end_bit
			position.special_epochs[rook_end] = 0
			self._search_append_square(position, rook_end)

		king_index = 1 if piece_code & self._BLACK_MASK else 0
		if piece_type_code == self._PIECE_CODES[PieceType.K]:
			position.king_squares[king_index] = end
		return undo

	@staticmethod
	def _search_remove_square(position: _SearchPosition, square: int) -> None:
		"""Remove an occupied square from the compact piece-square list."""
		position.piece_squares[position.square_indices[square]] = -1
		position.square_indices[square] = -1

	@staticmethod
	def _search_append_square(position: _SearchPosition, square: int) -> None:
		"""Append an occupied square to the compact piece-square list."""
		position.square_indices[square] = len(position.piece_squares)
		position.piece_squares.append(square)

	@staticmethod
	def _search_unmake_move(
		position: _SearchPosition,
		undo: _SearchUndo | _SearchUndoNormal,
	) -> None:
		"""Restore compact board state saved for a previously applied move."""
		if isinstance(undo, _SearchUndoNormal):
			current_end_code = position.cells[undo.end]
			if current_end_code:
				side_index = 1 if current_end_code & ChessEngine._BLACK_MASK else 0
				bit = 1 << undo.end
				position.occupied_masks[side_index] &= ~bit
				position.piece_masks[
					side_index * 6 + (current_end_code & ChessEngine._PIECE_MASK) - 1
				] &= ~bit
			position.cells[undo.start] = undo.start_code
			position.cells[undo.end] = undo.end_code
			if undo.start_code:
				side_index = 1 if undo.start_code & ChessEngine._BLACK_MASK else 0
				bit = 1 << undo.start
				position.occupied_masks[side_index] |= bit
				position.piece_masks[
					side_index * 6 + (undo.start_code & ChessEngine._PIECE_MASK) - 1
				] |= bit
			if undo.end_code:
				side_index = 1 if undo.end_code & ChessEngine._BLACK_MASK else 0
				bit = 1 << undo.end
				position.occupied_masks[side_index] |= bit
				position.piece_masks[
					side_index * 6 + (undo.end_code & ChessEngine._PIECE_MASK) - 1
				] |= bit
			position.square_indices[undo.start] = undo.start_index
			position.square_indices[undo.end] = undo.end_index
			if undo.start_index >= 0:
				position.piece_squares[undo.start_index] = undo.start
			if undo.end_index >= 0:
				position.piece_squares[undo.end_index] = undo.end
			del position.piece_squares[undo.piece_squares_length :]
			position.special_epochs[undo.start] = undo.start_special
			position.special_epochs[undo.end] = undo.end_special
			if undo.king_index >= 0:
				position.king_squares[undo.king_index] = undo.king_square
			position.special_epoch = undo.special_epoch
			return
		# Clear the post-move occupants before restoring the bounded saved state.
		current_end_code = position.cells[undo.end]
		if current_end_code:
			side_index = 1 if current_end_code & ChessEngine._BLACK_MASK else 0
			bit = 1 << undo.end
			position.occupied_masks[side_index] &= ~bit
			position.piece_masks[
				side_index * 6 + (current_end_code & ChessEngine._PIECE_MASK) - 1
			] &= ~bit
		if undo.victim_square >= 0:
			current_victim_code = position.cells[undo.victim_square]
			if current_victim_code:
				side_index = 1 if current_victim_code & ChessEngine._BLACK_MASK else 0
				bit = 1 << undo.victim_square
				position.occupied_masks[side_index] &= ~bit
				position.piece_masks[
					side_index * 6 + (current_victim_code & ChessEngine._PIECE_MASK) - 1
				] &= ~bit
		if undo.rook_start >= 0:
			current_rook_code = position.cells[undo.rook_end]
			if current_rook_code:
				side_index = 1 if current_rook_code & ChessEngine._BLACK_MASK else 0
				bit = 1 << undo.rook_end
				position.occupied_masks[side_index] &= ~bit
				position.piece_masks[
					side_index * 6 + (current_rook_code & ChessEngine._PIECE_MASK) - 1
				] &= ~bit
		position.cells[undo.start] = undo.start_code
		position.cells[undo.end] = undo.end_code
		if undo.start_code:
			side_index = 1 if undo.start_code & ChessEngine._BLACK_MASK else 0
			bit = 1 << undo.start
			position.occupied_masks[side_index] |= bit
			position.piece_masks[
				side_index * 6 + (undo.start_code & ChessEngine._PIECE_MASK) - 1
			] |= bit
		if undo.end_code:
			side_index = 1 if undo.end_code & ChessEngine._BLACK_MASK else 0
			bit = 1 << undo.end
			position.occupied_masks[side_index] |= bit
			position.piece_masks[
				side_index * 6 + (undo.end_code & ChessEngine._PIECE_MASK) - 1
			] |= bit
		position.square_indices[undo.start] = undo.start_index
		position.square_indices[undo.end] = undo.end_index
		if undo.start_index >= 0:
			position.piece_squares[undo.start_index] = undo.start
		if undo.end_index >= 0:
			position.piece_squares[undo.end_index] = undo.end
		if undo.victim_square >= 0:
			position.cells[undo.victim_square] = undo.victim_code
			if undo.victim_code:
				side_index = 1 if undo.victim_code & ChessEngine._BLACK_MASK else 0
				bit = 1 << undo.victim_square
				position.occupied_masks[side_index] |= bit
				position.piece_masks[
					side_index * 6 + (undo.victim_code & ChessEngine._PIECE_MASK) - 1
				] |= bit
			position.square_indices[undo.victim_square] = undo.victim_index
			position.piece_squares[undo.victim_index] = undo.victim_square
		if undo.rook_start >= 0:
			position.cells[undo.rook_start] = undo.rook_code
			if undo.rook_code:
				side_index = 1 if undo.rook_code & ChessEngine._BLACK_MASK else 0
				bit = 1 << undo.rook_start
				position.occupied_masks[side_index] |= bit
				position.piece_masks[
					side_index * 6 + (undo.rook_code & ChessEngine._PIECE_MASK) - 1
				] |= bit
			position.square_indices[undo.rook_start] = undo.rook_index
			position.piece_squares[undo.rook_index] = undo.rook_start
			position.cells[undo.rook_end] = undo.rook_end_code
			position.square_indices[undo.rook_end] = -1
		position.special_epochs[undo.start] = undo.start_special
		position.special_epochs[undo.end] = undo.end_special
		if undo.victim_square >= 0:
			position.special_epochs[undo.victim_square] = undo.victim_special
		if undo.rook_start >= 0:
			position.special_epochs[undo.rook_start] = undo.rook_special
			position.special_epochs[undo.rook_end] = undo.rook_end_special
		del position.piece_squares[undo.piece_squares_length :]
		if undo.king_index >= 0:
			position.king_squares[undo.king_index] = undo.king_square
		position.special_epoch = undo.special_epoch

	def _minimax(
		self,
		position: _SearchPosition,
		side: Side,
		depth: int,
		alpha: float,
		beta: float,
		deadline: float,
		metrics: SearchMetrics,
		ply: int,
		principal_variation: tuple[Move, ...],
	) -> tuple[int, tuple[Move, ...]]:
		"""Search a position recursively with alpha-beta pruning and principal variation tracking."""
		self._check_time(deadline)
		metrics.positions_evaluated += 1
		metrics.max_depth = max(metrics.max_depth, ply)
		moves = list(self._search_legal_moves(position, side))
		if not moves:
			if self._search_is_in_check(position, side):
				return (-self.MATE_SCORE if side is Side.black else self.MATE_SCORE), ()
			return self._search_evaluate(position), ()
		if depth == 0:
			return self._search_evaluate(position), ()

		preferred_move = principal_variation[ply] if ply < len(principal_variation) else None
		moves = self._order_moves(moves, preferred_move)
		if side is Side.black:
			score = float("-inf")
			next_side = Side.white
			best_pv: tuple[Move, ...] = ()
			for move in moves:
				undo = self._search_make_move(position, move)
				try:
					child_score, child_pv = self._minimax(
						position,
						next_side,
						depth - 1,
						alpha,
						beta,
						deadline,
						metrics,
						ply + 1,
						principal_variation,
					)
				finally:
					self._search_unmake_move(position, undo)
				if child_score > score:
					score = child_score
					best_pv = (move, *child_pv)
				alpha = max(alpha, score)
				if alpha >= beta:
					break
		else:
			score = float("inf")
			next_side = Side.black
			best_pv = ()
			for move in moves:
				undo = self._search_make_move(position, move)
				try:
					child_score, child_pv = self._minimax(
						position,
						next_side,
						depth - 1,
						alpha,
						beta,
						deadline,
						metrics,
						ply + 1,
						principal_variation,
					)
				finally:
					self._search_unmake_move(position, undo)
				if child_score < score:
					score = child_score
					best_pv = (move, *child_pv)
				beta = min(beta, score)
				if alpha >= beta:
					break
		return int(score), best_pv

	def _order_moves(self, moves: list[Move], preferred_move: Move | None) -> list[Move]:
		"""Place a principal-variation move first when it is available."""
		if preferred_move is None:
			return moves
		try:
			preferred_index = moves.index(preferred_move)
		except ValueError:
			return moves
		moves.insert(0, moves.pop(preferred_index))
		return moves

	def _evaluate(self, position: dict[Field, Piece]) -> int:
		"""Score material and missing kings in a public board dictionary."""
		black_king_present = any(
			piece.side is Side.black and piece.piece is PieceType.K for piece in position.values()
		)
		white_king_present = any(
			piece.side is Side.white and piece.piece is PieceType.K for piece in position.values()
		)
		if not black_king_present:
			return -self.MATE_SCORE
		if not white_king_present:
			return self.MATE_SCORE

		score = 0
		for piece in position.values():
			value = self.PIECE_VALUES[piece.piece]
			score += value if piece.side is Side.black else -value
		return score

	def _check_time(self, deadline: float) -> None:
		"""Stop search when cancelled or when its monotonic deadline is reached."""
		stop_event = getattr(self._call_state, "stop_event", None)
		if (stop_event is not None and stop_event.is_set()) or monotonic() >= deadline:
			raise _SearchTimeout

	@staticmethod
	def _copy_position(position: dict[Field, Piece]) -> dict[Field, Piece]:
		"""Copy public board pieces before reference-position move generation."""
		return {
			field: Piece(piece.side, piece.piece, moved=piece.moved, special=piece.special)
			for field, piece in position.items()
		}

	def _make_move(self, position: dict[Field, Piece], move: Move) -> _MoveUndo:
		"""Apply a move to a public dictionary and retain its undo state."""
		piece = position[move.start]
		piece_state = (piece.piece, piece.moved, piece.special)
		is_castling = piece.piece is PieceType.K and abs(move.end.value[0] - move.start.value[0]) == 2
		is_pawn_double_step = (
			piece.piece is PieceType.P
			and move.start.value[0] == move.end.value[0]
			and abs(move.end.value[1] - move.start.value[1]) == 2
		)
		is_en_passant = (
			piece.piece is PieceType.P
			and move.start.value[0] != move.end.value[0]
			and move.end not in position
		)

		rook: Piece | None = None
		rook_state: tuple[PieceType, bool, bool] | None = None
		if is_castling:
			rank = move.start.value[1]
			king_side = move.end.value[0] > move.start.value[0]
			rook_start = Field((7 if king_side else 0, rank))
			rook = position[rook_start]
			rook_state = (rook.piece, rook.moved, rook.special)

		special_pieces = tuple(candidate for candidate in position.values() if candidate.special)
		undo = _MoveUndo(position.copy(), piece, piece_state, rook, rook_state, special_pieces)
		for special_piece in special_pieces:
			special_piece.special = False

		position.pop(move.start)
		if is_en_passant:
			position.pop(Field((move.end.value[0], move.start.value[1])), None)
		piece.moved = True
		piece.special = is_castling or is_pawn_double_step
		if move.promotion is not None:
			piece.piece = move.promotion
		position[move.end] = piece

		if is_castling:
			rank = move.start.value[1]
			king_side = move.end.value[0] > move.start.value[0]
			rook_start = Field((7 if king_side else 0, rank))
			rook_end = Field((5 if king_side else 3, rank))
			rook = position.pop(rook_start)
			rook.moved = True
			rook.special = False
			position[rook_end] = rook

		return undo

	@staticmethod
	def _unmake_move(position: dict[Field, Piece], undo: _MoveUndo) -> None:
		"""Restore public dictionary state saved for a reference move."""
		position.clear()
		position.update(undo.position)
		undo.piece.piece, undo.piece.moved, undo.piece.special = undo.piece_state
		if undo.rook is not None and undo.rook_state is not None:
			undo.rook.piece, undo.rook.moved, undo.rook.special = undo.rook_state
		for special_piece in undo.special_pieces:
			special_piece.special = True

	@profile
	def _apply(self, position: dict[Field, Piece], move: Move) -> dict[Field, Piece]:
		"""Return a copied public position after applying a move."""
		next_position = {
			field: Piece(piece.side, piece.piece, moved=piece.moved, special=False)
			for field, piece in position.items()
		}
		piece = next_position.pop(move.start)
		is_castling = piece.piece is PieceType.K and abs(move.end.value[0] - move.start.value[0]) == 2
		is_pawn_double_step = (
			piece.piece is PieceType.P
			and move.start.value[0] == move.end.value[0]
			and abs(move.end.value[1] - move.start.value[1]) == 2
		)
		is_en_passant = (
			piece.piece is PieceType.P
			and move.start.value[0] != move.end.value[0]
			and move.end not in next_position
		)
		piece = Piece(piece.side, piece.piece, moved=True, special=is_castling or is_pawn_double_step)
		if move.promotion is not None:
			piece.piece = move.promotion
		if is_en_passant:
			next_position.pop(Field((move.end.value[0], move.start.value[1])), None)
		next_position[move.end] = piece
		if is_castling:
			rank = move.start.value[1]
			king_side = move.end.value[0] > move.start.value[0]
			rook_start = Field((7 if king_side else 0, rank))
			rook_end = Field((5 if king_side else 3, rank))
			rook = next_position.pop(rook_start)
			next_position[rook_end] = Piece(rook.side, rook.piece, moved=True, special=False)
		return next_position

	def _legal_moves(
		self,
		position: dict[Field, Piece],
		side: Side,
		*,
		search_position: bool = False,
	) -> Iterator[Move]:
		"""Yield legal reference-position moves and optionally reuse caller-owned state."""
		if not search_position:
			position = self._copy_position(position)
		king_square = next(
			(
				field
				for field, piece in position.items()
				if piece.side is side and piece.piece is PieceType.K
			),
			None,
		)
		if king_square is None:
			return

		attacking_side = Side.white if side is Side.black else Side.black
		for move in self._pseudo_legal_moves(position, side):
			undo = self._make_move(position, move)
			try:
				next_king_square = move.end if move.start is king_square else king_square
				is_attacked = self._is_square_attacked(position, next_king_square, attacking_side)
			finally:
				self._unmake_move(position, undo)
			if not is_attacked:
				yield move

	def _pseudo_legal_moves(self, position: dict[Field, Piece], side: Side) -> Iterator[Move]:
		"""Yield movement candidates from a public dictionary without king-safety filtering."""
		for start, piece in tuple(position.items()):
			if piece.side is not side:
				continue
			x, y = start.value

			if piece.piece is PieceType.P:
				direction = 1 if side is Side.white else -1
				start_rank = 1 if side is Side.white else 6
				final_rank = 7 if side is Side.white else 0
				forward_y = y + direction
				if self._inside(x, forward_y) and Field((x, forward_y)) not in position:
					yield from self._move(start, x, forward_y, final_rank)
					double_y = y + 2 * direction
					if y == start_rank and not piece.moved and Field((x, double_y)) not in position:
						yield Move(start, Field((x, double_y)))
				for target_x in (x - 1, x + 1):
					if not self._inside(target_x, forward_y):
						continue
					target = position.get(Field((target_x, forward_y)))
					if target is not None and target.side is not side and target.piece is not PieceType.K:
						yield from self._move(start, target_x, forward_y, final_rank)
					elif y == (4 if side is Side.white else 3):
						victim = position.get(Field((target_x, y)))
						if (
							victim is not None
							and victim.side is not side
							and victim.piece is PieceType.P
							and victim.moved
							and victim.special
						):
							yield Move(start, Field((target_x, forward_y)))
				continue

			if piece.piece is PieceType.k:
				for dx, dy in self._KNIGHT_STEPS:
					yield from self._step_move(position, side, start, x + dx, y + dy)
				continue

			if piece.piece is PieceType.K:
				for dx, dy in self._KING_STEPS:
					yield from self._step_move(position, side, start, x + dx, y + dy)
				yield from self._castling_moves(position, side, start, piece)
				continue

			directions: tuple[tuple[int, int], ...] = ()
			if piece.piece in (PieceType.R, PieceType.Q):
				directions += self._ROOK_DIRECTIONS
			if piece.piece in (PieceType.B, PieceType.Q):
				directions += self._BISHOP_DIRECTIONS
			for dx, dy in directions:
				target_x, target_y = x + dx, y + dy
				while self._inside(target_x, target_y):
					target = position.get(Field((target_x, target_y)))
					if target is None:
						yield Move(start, Field((target_x, target_y)))
					else:
						if target.side is not side and target.piece is not PieceType.K:
							yield Move(start, Field((target_x, target_y)))
						break
					target_x += dx
					target_y += dy

	def _castling_moves(
		self,
		position: dict[Field, Piece],
		side: Side,
		king_start: Field,
		king: Piece,
	) -> Iterator[Move]:
		"""Yield castling moves that meet the reference implementation's rules."""
		home_rank = 0 if side is Side.white else 7
		if king.moved or king_start != Field((4, home_rank)):
			return

		attacking_side = Side.white if side is Side.black else Side.black
		if self._is_square_attacked(position, king_start, attacking_side):
			return

		for king_side in (True, False):
			rook_start = Field((7 if king_side else 0, home_rank))
			rook = position.get(rook_start)
			if rook is None or rook.side is not side or rook.piece is not PieceType.R or rook.moved:
				continue

			empty_files = (5, 6) if king_side else (1, 2, 3)
			if any(Field((file_index, home_rank)) in position for file_index in empty_files):
				continue

			transit_file = 5 if king_side else 3
			transit_square = Field((transit_file, home_rank))
			transit_position = position.copy()
			transit_position.pop(king_start)
			transit_position[transit_square] = Piece(side, PieceType.K, moved=True)
			if self._is_square_attacked(transit_position, transit_square, attacking_side):
				continue

			destination = Field((6 if king_side else 2, home_rank))
			yield Move(king_start, destination)

	def _step_move(
		self,
		position: dict[Field, Piece],
		side: Side,
		start: Field,
		x: int,
		y: int,
	) -> Iterator[Move]:
		"""Yield a legal knight or king destination in the reference implementation."""
		if not self._inside(x, y):
			return
		target = position.get(Field((x, y)))
		if target is None or (target.side is not side and target.piece is not PieceType.K):
			yield Move(start, Field((x, y)))

	def _is_in_check(self, position: dict[Field, Piece], side: Side) -> bool:
		"""Check whether the specified side's king is attacked in public state."""
		king_square = next(
			(
				field
				for field, piece in position.items()
				if piece.side is side and piece.piece is PieceType.K
			),
			None,
		)
		if king_square is None:
			return True
		attacking_side = Side.white if side is Side.black else Side.black
		return self._is_square_attacked(position, king_square, attacking_side)

	def _is_square_attacked(self, position: dict[Field, Piece], square: Field, by_side: Side) -> bool:
		"""Check whether a public board square is attacked by the specified side."""
		index = square.value[1] * 8 + square.value[0]

		pawn_origins = _PAWN_ATTACK_ORIGINS[0 if by_side is Side.white else 1][index]
		for origin in pawn_origins:
			piece = position.get(Field((origin % 8, origin // 8)))
			if piece is not None and piece.side is by_side and piece.piece is PieceType.P:
				return True

		for origin in _KNIGHT_TARGETS_BY_SQUARE[index]:
			piece = position.get(Field((origin % 8, origin // 8)))
			if piece is not None and piece.side is by_side and piece.piece is PieceType.k:
				return True

		for origin in _KING_TARGETS_BY_SQUARE[index]:
			piece = position.get(Field((origin % 8, origin // 8)))
			if piece is not None and piece.side is by_side and piece.piece is PieceType.K:
				return True

		for ray in _ROOK_RAYS_BY_SQUARE[index]:
			for origin in ray:
				piece = position.get(Field((origin % 8, origin // 8)))
				if piece is not None:
					if piece.side is by_side and piece.piece in (PieceType.R, PieceType.Q):
						return True
					break

		for ray in _BISHOP_RAYS_BY_SQUARE[index]:
			for origin in ray:
				piece = position.get(Field((origin % 8, origin // 8)))
				if piece is not None:
					if piece.side is by_side and piece.piece in (PieceType.B, PieceType.Q):
						return True
					break
		return False

	def _move(self, start: Field, x: int, y: int, final_rank: int) -> Iterator[Move]:
		"""Create public reference moves, including every promotion type."""
		end = Field((x, y))
		if y == final_rank:
			for promotion in self.PROMOTION_TYPES:
				yield Move(start, end, promotion)
		else:
			yield Move(start, end)

	def _inside(self, x: int, y: int) -> bool:
		"""Check whether coordinates identify an on-board square."""
		return 0 <= x < 8 and 0 <= y < 8
