from __future__ import annotations

import sys
from dataclasses import dataclass
from threading import Event, Lock, Thread, Timer
from typing import TextIO

from engine.config import DEFAULT_MAX_DEPTH, DEFAULT_TIME_LIMIT
from engine.core import ChessEngine
from engine.data import ChessBoard, Field, Move, Piece, PieceType, SearchMetrics, Side


_GO_ARGUMENTS = {
	"searchmoves",
	"ponder",
	"wtime",
	"btime",
	"winc",
	"binc",
	"movestogo",
	"depth",
	"nodes",
	"mate",
	"movetime",
	"infinite",
}
_FEN_PIECES = {
	"P": PieceType.P,
	"R": PieceType.R,
	"B": PieceType.B,
	"N": PieceType.k,
	"K": PieceType.K,
	"Q": PieceType.Q,
}


@dataclass(slots=True)
class _SearchRequest:
	depth: int
	search_time: float
	time_limit: float
	ponder: bool
	unbounded: bool
	searchmoves: tuple[Move, ...] | None


def parse_uci_move(text: str) -> Move:
	"""Parse standard UCI coordinates, including the standard ``n`` promotion."""
	if len(text) == 5 and text[-1].lower() == "n":
		text = f"{text[:4]}k"
	return Move.from_string(text)


def format_uci_move(move: Move) -> str:
	"""Format a move using standard UCI coordinate notation."""
	promotion = move.promotion.value.lower() if move.promotion is not None else ""
	if move.promotion is PieceType.k:
		promotion = "n"
	return f"{move.start.name}{move.end.name}{promotion}"


def parse_fen(fen: str) -> tuple[ChessBoard, Side]:
	"""Build the engine's board representation from a six-field FEN string."""
	fields = fen.split()
	if len(fields) != 6:
		raise ValueError("FEN must contain six fields")
	placement, active_color, castling, en_passant, halfmove, fullmove = fields
	try:
		halfmove_clock = int(halfmove)
		fullmove_number = int(fullmove)
	except ValueError as error:
		raise ValueError("FEN move counters must be integers") from error
	if halfmove_clock < 0 or fullmove_number < 1:
		raise ValueError("FEN move counters are out of range")
	if active_color not in ("w", "b"):
		raise ValueError("FEN active color must be 'w' or 'b'")
	if castling != "-" and (
		any(right not in "KQkq" for right in castling) or len(set(castling)) != len(castling)
	):
		raise ValueError("FEN castling rights are invalid")
	if en_passant != "-":
		try:
			ep_target = Field[en_passant]
		except KeyError as error:
			raise ValueError("FEN en-passant square is invalid") from error
		expected_rank = 5 if active_color == "w" else 2
		if ep_target.value[1] != expected_rank:
			raise ValueError("FEN en-passant square is on the wrong rank")
	else:
		ep_target = None

	board = ChessBoard()
	ranks = placement.split("/")
	if len(ranks) != 8:
		raise ValueError("FEN piece placement must contain eight ranks")
	for fen_rank, rank_text in enumerate(ranks):
		file_index = 0
		board_rank = 7 - fen_rank
		for character in rank_text:
			if character in "12345678":
				file_index += int(character)
				continue
			piece_type = _FEN_PIECES.get(character.upper())
			if piece_type is None or file_index >= 8:
				raise ValueError("FEN piece placement is invalid")
			side = Side.white if character.isupper() else Side.black
			field = Field((file_index, board_rank))
			is_pawn = piece_type is PieceType.P
			start_rank = 1 if side is Side.white else 6
			side_castling_rights = "KQ" if side is Side.white else "kq"
			has_castling_right = piece_type is PieceType.K and any(
				right in castling for right in side_castling_rights
			)
			if piece_type is PieceType.R and board_rank == (0 if side is Side.white else 7):
				king_side_right = "K" if side is Side.white else "k"
				queen_side_right = "Q" if side is Side.white else "q"
				has_castling_right = (
					(file_index == 7 and king_side_right in castling)
					or (file_index == 0 and queen_side_right in castling)
				)
			board[field] = Piece(
				side,
				piece_type,
				moved=not (is_pawn and board_rank == start_rank) and not has_castling_right,
			)
			file_index += 1
		if file_index != 8:
			raise ValueError("FEN rank does not describe eight squares")

	for side in Side:
		if sum(
			piece.side is side and piece.piece is PieceType.K
			for piece in board.board.values()
		) != 1:
			raise ValueError("FEN must contain exactly one king per side")

	if ep_target is not None:
		file_index, target_rank = ep_target.value
		victim_rank = target_rank - 1 if active_color == "w" else target_rank + 1
		victim_field = Field((file_index, victim_rank))
		victim = board[victim_field]
		expected_side = Side.black if active_color == "w" else Side.white
		if victim is None or victim.side is not expected_side or victim.piece is not PieceType.P:
			raise ValueError("FEN en-passant square has no pawn that just advanced")
		victim.moved = True
		victim.special = True

	return board, Side.white if active_color == "w" else Side.black


def _copy_board(board: ChessBoard) -> ChessBoard:
	copied = ChessBoard()
	copied.board = {
		field: Piece(piece.side, piece.piece, piece.moved, piece.special)
		for field, piece in board.board.items()
	}
	return copied


class UCIApplication:
	"""Serve UCI commands while the shared engine searches on a worker thread."""

	def __init__(
		self,
		input_stream: TextIO = sys.stdin,
		output_stream: TextIO = sys.stdout,
	) -> None:
		self.input_stream = input_stream
		self.output_stream = output_stream
		self.engine = ChessEngine(
			max_depth=DEFAULT_MAX_DEPTH,
			time_limit=DEFAULT_TIME_LIMIT,
			use_opening_book=True,
		)
		self.max_depth = max(1, min(DEFAULT_MAX_DEPTH, 128))
		self.move_overhead_ms = 10
		self.use_opening_book = True
		self.board = ChessBoard()
		self.board.start()
		self.side_to_move = Side.white
		self._output_lock = Lock()
		self._search_thread: Thread | None = None
		self._stop_event: Event | None = None
		self._ponder_timer: Timer | None = None
		self._pondering = False
		self._ponder_time_limit: float | None = None

	def send(self, message: str) -> None:
		with self._output_lock:
			print(message, file=self.output_stream, flush=True)

	def run(self) -> None:
		for raw_line in self.input_stream:
			line = raw_line.strip()
			if not line:
				continue
			command, _, arguments = line.partition(" ")
			try:
				if not self._dispatch(command.lower(), arguments.strip()):
					return
			except (KeyError, ValueError) as error:
				self.send(f"info string {error}")
				if command.lower() == "go":
					self.send("bestmove 0000")
		self._stop_search()

	def _dispatch(self, command: str, arguments: str) -> bool:
		if command == "uci":
			self.send("id name Chess Engine")
			self.send("id author varkenvarken")
			self.send(f"option name Max Depth type spin default {self.max_depth} min 1 max 128")
			self.send("option name Move Overhead type spin default 10 min 0 max 5000")
			self.send(f"option name OwnBook type check default {'true' if self.use_opening_book else 'false'}")
			self.send("uciok")
		elif command == "isready":
			self.send("readyok")
		elif command == "setoption":
			self._set_option(arguments)
		elif command == "ucinewgame":
			self._stop_search()
			self.board = ChessBoard()
			self.board.start()
			self.side_to_move = Side.white
		elif command == "position":
			self._stop_search()
			self._set_position(arguments)
		elif command == "go":
			self._stop_search()
			self._start_search(arguments)
		elif command == "stop":
			self._stop_search()
		elif command == "ponderhit":
			self._ponderhit()
		elif command == "quit":
			self._stop_search()
			return False
		return True

	def _set_option(self, arguments: str) -> None:
		prefix = "name "
		if not arguments.lower().startswith(prefix):
			raise ValueError("setoption requires a name")
		option_text = arguments[len(prefix):]
		name, separator, value = option_text.partition(" value ")
		if not separator:
			value = ""
		option = name.strip().lower()
		if option == "max depth":
			depth = int(value)
			if not 1 <= depth <= 128:
				raise ValueError("Max Depth must be between 1 and 128")
			self.max_depth = depth
		elif option == "move overhead":
			overhead = int(value)
			if not 0 <= overhead <= 5000:
				raise ValueError("Move Overhead must be between 0 and 5000")
			self.move_overhead_ms = overhead
		elif option == "ownbook":
			if value.lower() not in ("true", "false"):
				raise ValueError("OwnBook value must be true or false")
			self.use_opening_book = value.lower() == "true"

	def _set_position(self, arguments: str) -> None:
		tokens = arguments.split()
		if not tokens:
			raise ValueError("position requires startpos or fen")
		if tokens[0] == "startpos":
			board = ChessBoard()
			board.start()
			side = Side.white
			move_tokens = tokens[1:]
		elif tokens[0] == "fen":
			try:
				moves_index = tokens.index("moves", 1)
			except ValueError:
				moves_index = len(tokens)
			board, side = parse_fen(" ".join(tokens[1:moves_index]))
			move_tokens = tokens[moves_index:] if moves_index < len(tokens) else []
		else:
			raise ValueError("position must start with startpos or fen")

		if move_tokens:
			if move_tokens[0] != "moves":
				raise ValueError("expected 'moves' after position")
			move_tokens = move_tokens[1:]
		for notation in move_tokens:
			move = parse_uci_move(notation)
			if not any(
				candidate == move
				for candidate in self.engine._legal_moves(board.board, side)
			):
				raise ValueError(f"illegal move in position: {notation}")
			board.apply(move)
			side = Side.black if side is Side.white else Side.white
		self.board = board
		self.side_to_move = side

	def _start_search(self, arguments: str) -> None:
		parameters = self._parse_go(arguments)
		side = self.side_to_move
		board = _copy_board(self.board)
		stop_event = Event()
		self._stop_event = stop_event
		self._pondering = parameters.ponder
		self._ponder_time_limit = parameters.time_limit

		def report_progress(
			depth: int,
			move: Move,
			score: int,
			metrics: SearchMetrics,
		) -> None:
			score_for_side = score if side is Side.black else -score
			elapsed_ms = max(1, round(metrics.time_seconds * 1000))
			nodes = metrics.positions_evaluated
			nps = nodes * 1000 // elapsed_ms
			self.send(
				f"info depth {depth} score cp {max(-30000, min(30000, score_for_side * 100))} "
				f"nodes {nodes} time {elapsed_ms} nps {nps} pv {format_uci_move(move)}"
			)

		def search() -> None:
			try:
				while True:
					move = self.engine.choose_move(
						board,
						side,
						max_depth=parameters.depth,
						time_limit=parameters.search_time,
						stop_event=stop_event,
						progress_callback=report_progress,
						search_moves=parameters.searchmoves,
						use_opening_book=self.use_opening_book and not parameters.unbounded,
					)
					if not parameters.unbounded or stop_event.is_set():
						break
					if move is None:
						stop_event.wait()
						break
				self.send(f"bestmove {format_uci_move(move) if move is not None else '0000'}")
			except Exception as error:
				self.send(f"info string search failed: {error}")
				self.send("bestmove 0000")
			finally:
				self._cancel_ponder_timer()
				self._search_thread = None
				self._stop_event = None
				self._pondering = False
				self._ponder_time_limit = None

		self._search_thread = Thread(target=search, name="uci-search", daemon=True)
		self._search_thread.start()

	def _parse_go(self, arguments: str) -> _SearchRequest:
		tokens = arguments.split()
		values: dict[str, int] = {}
		flags: set[str] = set()
		searchmove_tokens: list[str] = []
		has_searchmoves = False
		index = 0
		while index < len(tokens):
			token = tokens[index].lower()
			if token in ("infinite", "ponder"):
				flags.add(token)
				index += 1
			elif token == "searchmoves":
				has_searchmoves = True
				index += 1
				while index < len(tokens) and tokens[index].lower() not in _GO_ARGUMENTS:
					searchmove_tokens.append(tokens[index])
					index += 1
			elif token in _GO_ARGUMENTS:
				if index + 1 >= len(tokens):
					raise ValueError(f"go {token} requires a value")
				try:
					values[token] = int(tokens[index + 1])
				except ValueError as error:
					raise ValueError(f"go {token} must be an integer") from error
				index += 2
			else:
				index += 1

		for key, value in values.items():
			if value < 0 or (key in ("depth", "movestogo", "mate") and value < 1):
				raise ValueError(f"go {key} value is out of range")
		if values.get("depth", 1) > 128:
			raise ValueError("go depth cannot exceed 128")

		clock_key = "wtime" if self.side_to_move is Side.white else "btime"
		increment_key = "winc" if self.side_to_move is Side.white else "binc"
		clock_ms = values.get(clock_key)
		increment_ms = values.get(increment_key, 0)
		if "movetime" in values:
			time_limit = max(0.001, values["movetime"] / 1000)
		elif clock_ms is not None:
			moves_to_go = values.get("movestogo", 30)
			available_ms = max(1, clock_ms - self.move_overhead_ms)
			time_limit = min(
				available_ms / 1000 * 0.8,
				(available_ms / moves_to_go + increment_ms * 0.8) / 1000,
			)
			time_limit = max(0.001, time_limit)
		elif "depth" in values:
			time_limit = 1_000_000_000.0
		else:
			time_limit = DEFAULT_TIME_LIMIT

		is_unbounded = "infinite" in flags or "ponder" in flags
		search_time = 1_000_000_000.0 if is_unbounded else time_limit
		depth = values.get("depth", 128 if is_unbounded else self.max_depth)
		searchmoves = None
		if has_searchmoves:
			legal_moves = list(self.engine._legal_moves(self.board.board, self.side_to_move))
			searchmoves = tuple(
				move
				for token in searchmove_tokens
				for move in (parse_uci_move(token),)
				if move in legal_moves
			)
		return _SearchRequest(
			depth,
			search_time,
			time_limit,
			"ponder" in flags,
			is_unbounded,
			searchmoves,
		)

	def _ponderhit(self) -> None:
		if not self._pondering or self._stop_event is None:
			return
		self._pondering = False
		time_limit = self._ponder_time_limit or DEFAULT_TIME_LIMIT
		self._ponder_timer = Timer(time_limit, self._stop_event.set)
		self._ponder_timer.daemon = True
		self._ponder_timer.start()

	def _cancel_ponder_timer(self) -> None:
		if self._ponder_timer is not None:
			self._ponder_timer.cancel()
			self._ponder_timer = None

	def _stop_search(self) -> None:
		thread = self._search_thread
		if thread is None:
			return
		if self._stop_event is not None:
			self._stop_event.set()
		self._cancel_ponder_timer()
		thread.join()
		self._search_thread = None
		self._stop_event = None
		self._pondering = False
		self._ponder_time_limit = None


def main() -> None:
	UCIApplication().run()


if __name__ == "__main__":
	main()
