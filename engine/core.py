from __future__ import annotations

from time import monotonic

from engine.data import ChessBoard, Field, Move, Piece, PieceType, Side


class _SearchTimeout(Exception):
	pass


class ChessEngine:
	"""Material-only minimax engine with iterative deepening and alpha-beta pruning."""

	PIECE_VALUES = {
		PieceType.P: 1,
		PieceType.k: 3,
		PieceType.B: 3,
		PieceType.R: 5,
		PieceType.Q: 9,
		PieceType.K: 0,
	}
	_KNIGHT_STEPS = ((1, 2), (2, 1), (2, -1), (1, -2), (-1, -2), (-2, -1), (-2, 1), (-1, 2))
	_KING_STEPS = ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))
	_ROOK_DIRECTIONS = ((1, 0), (-1, 0), (0, 1), (0, -1))
	_BISHOP_DIRECTIONS = ((1, 1), (1, -1), (-1, 1), (-1, -1))

	def __init__(self, max_depth: int = 3, time_limit: float = 1.0) -> None:
		if max_depth < 1:
			raise ValueError("max_depth must be at least 1")
		if time_limit <= 0:
			raise ValueError("time_limit must be greater than 0")
		self.max_depth = max_depth
		self.time_limit = time_limit
		self._deadline = 0.0

	def is_move_valid(self, board: ChessBoard, move: Move, side: Side) -> bool:
		"""Check piece movement and occupancy, without checking king safety."""
		return any(
			candidate.start is move.start and candidate.end is move.end
			for candidate in self._legal_moves(board.board, side)
		)

	def choose_move(self, board: ChessBoard, side: Side = Side.black) -> Move | None:
		"""Return the best move found before the configured search limits."""
		position = board.board
		moves = list(self._legal_moves(position, side))
		if not moves:
			return None

		self._deadline = monotonic() + self.time_limit
		best_move = moves[0]
		for depth in range(1, self.max_depth + 1):
			iteration_move = best_move
			iteration_score = float("-inf")
			alpha = float("-inf")
			beta = float("inf")
			try:
				for move in moves:
					self._check_time()
					next_position = self._apply(position, move)
					score = self._minimax(next_position, Side.white, depth - 1, alpha, beta)
					if score > iteration_score:
						iteration_score = score
						iteration_move = move
					alpha = max(alpha, iteration_score)
				best_move = iteration_move
			except _SearchTimeout:
				break
		return best_move

	def _minimax(
		self,
		position: dict[Field, Piece],
		side: Side,
		depth: int,
		alpha: float,
		beta: float,
	) -> int:
		self._check_time()
		if depth == 0:
			return self._evaluate(position)

		moves = list(self._legal_moves(position, side))
		if not moves:
			return self._evaluate(position)

		if side is Side.black:
			score = float("-inf")
			next_side = Side.white
			for move in moves:
				score = max(score, self._minimax(self._apply(position, move), next_side, depth - 1, alpha, beta))
				alpha = max(alpha, score)
				if alpha >= beta:
					break
		else:
			score = float("inf")
			next_side = Side.black
			for move in moves:
				score = min(score, self._minimax(self._apply(position, move), next_side, depth - 1, alpha, beta))
				beta = min(beta, score)
				if alpha >= beta:
					break
		return int(score)

	def _evaluate(self, position: dict[Field, Piece]) -> int:
		score = 0
		for piece in position.values():
			value = self.PIECE_VALUES[piece.piece]
			score += value if piece.side is Side.black else -value
		return score

	def _check_time(self) -> None:
		if monotonic() >= self._deadline:
			raise _SearchTimeout

	def _apply(self, position: dict[Field, Piece], move: Move) -> dict[Field, Piece]:
		next_position = position.copy()
		piece = next_position.pop(move.start)
		piece = Piece(piece.side, piece.piece, moved=True, special=False)
		if move.promotion is not None:
			piece.piece = move.promotion
		next_position[move.end] = piece
		return next_position

	def _legal_moves(self, position: dict[Field, Piece], side: Side):
		for start, piece in position.items():
			if piece.side is not side:
				continue
			x, y = start.value

			if piece.piece is PieceType.P:
				direction = 1 if side is Side.white else -1
				start_rank = 1 if side is Side.white else 6
				final_rank = 7 if side is Side.white else 0
				forward_y = y + direction
				if self._inside(x, forward_y) and Field((x, forward_y)) not in position:
					yield self._move(start, x, forward_y, final_rank)
					double_y = y + 2 * direction
					if y == start_rank and not piece.moved and Field((x, double_y)) not in position:
						yield Move(start, Field((x, double_y)))
				for target_x in (x - 1, x + 1):
					if not self._inside(target_x, forward_y):
						continue
					target = position.get(Field((target_x, forward_y)))
					if target is not None and target.side is not side and target.piece is not PieceType.K:
						yield self._move(start, target_x, forward_y, final_rank)
				continue

			if piece.piece is PieceType.k:
				for dx, dy in self._KNIGHT_STEPS:
					yield from self._step_move(position, side, start, x + dx, y + dy)
				continue

			if piece.piece is PieceType.K:
				for dx, dy in self._KING_STEPS:
					yield from self._step_move(position, side, start, x + dx, y + dy)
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

	def _step_move(self, position: dict[Field, Piece], side: Side, start: Field, x: int, y: int):
		if not self._inside(x, y):
			return
		target = position.get(Field((x, y)))
		if target is None or (target.side is not side and target.piece is not PieceType.K):
			yield Move(start, Field((x, y)))

	def _move(self, start: Field, x: int, y: int, final_rank: int) -> Move:
		promotion = PieceType.Q if y == final_rank else None
		return Move(start, Field((x, y)), promotion)

	def _inside(self, x: int, y: int) -> bool:
		return 0 <= x < 8 and 0 <= y < 8
