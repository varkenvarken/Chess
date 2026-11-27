import os
import selectors
import subprocess
import sys
from pathlib import Path

import pytest

from engine.core import ChessEngine
from engine.data import Field, Move, Side
from uci.protocol import format_uci_move, parse_fen, parse_uci_move


ROOT = Path(__file__).resolve().parents[1]


def test_uci_move_notation_uses_n_for_knight_promotion():
	move = parse_uci_move("a7a8n")

	assert move == Move.from_string("a7a8k")
	assert format_uci_move(move) == "a7a8n"


def test_fen_preserves_castling_and_en_passant_rights():
	castling_board, side = parse_fen("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
	en_passant_board, en_passant_side = parse_fen(
		"rnbqkbnr/1pp1pppp/p7/3pP3/8/8/PPPP1PPP/RNBQKBNR w KQkq d6 0 3"
	)
	engine = ChessEngine(use_opening_book=False)

	assert side is Side.white
	assert Move.from_string("e1g1") in engine._legal_moves(castling_board.board, side)
	assert Move.from_string("e1c1") in engine._legal_moves(castling_board.board, side)
	assert en_passant_side is Side.white
	assert Move.from_string("e5d6") in engine._legal_moves(en_passant_board.board, side)
	assert en_passant_board[Field.d5].special is True


@pytest.mark.parametrize(
	"fen",
	[
		"8/8/8/8/8/8/8/8 w - - 0 1",
		"8/8/8/8/8/8/8/4K2k w - - 0",
		"8/8/8/8/8/8/8/4K2k x - - 0 1",
	],
)
def test_fen_rejects_malformed_positions(fen):
	with pytest.raises(ValueError):
		parse_fen(fen)


def test_choose_move_honors_stop_event_after_completed_iteration(started_board):
	from threading import Event

	engine = ChessEngine(max_depth=8, time_limit=30, use_opening_book=False)
	stop_event = Event()
	completed_depths = []

	def stop_after_first_depth(depth, move, score, metrics):
		completed_depths.append(depth)
		stop_event.set()

	move = engine.choose_move(
		started_board,
		Side.white,
		stop_event=stop_event,
		progress_callback=stop_after_first_depth,
	)

	assert move is not None
	assert completed_depths == [1]
	assert engine.last_metrics.max_depth == 1


class UCIProcess:
	def __init__(self):
		self.process = subprocess.Popen(
			[sys.executable, "-m", "uci"],
			cwd=ROOT,
			stdin=subprocess.PIPE,
			stdout=subprocess.PIPE,
			stderr=subprocess.PIPE,
			bufsize=0,
		)
		self.selector = selectors.DefaultSelector()
		self.selector.register(self.process.stdout, selectors.EVENT_READ)
		self.buffer = b""

	def send(self, command):
		self.process.stdin.write(f"{command}\n".encode())

	def read_line(self, timeout=5):
		while b"\n" not in self.buffer:
			events = self.selector.select(timeout)
			if not events:
				raise AssertionError(f"UCI engine timed out; buffered output: {self.buffer!r}")
			chunk = os.read(self.process.stdout.fileno(), 4096)
			if not chunk:
				raise AssertionError("UCI engine exited before replying")
			self.buffer += chunk
		line, self.buffer = self.buffer.split(b"\n", 1)
		return line.decode().strip()

	def read_until(self, expected):
		lines = []
		while True:
			line = self.read_line()
			lines.append(line)
			if expected(line):
				return lines

	def close(self):
		if self.process.poll() is None:
			self.send("quit")
			try:
				self.process.wait(timeout=5)
			except subprocess.TimeoutExpired:
				self.process.terminate()
				self.process.wait(timeout=5)
		self.selector.close()
		self.process.stdout.close()
		self.process.stdin.close()
		self.process.stderr.close()


def test_uci_streams_search_and_stops_without_blocking_commands():
	uci = UCIProcess()
	try:
		uci.send("uci")
		handshake = uci.read_until(lambda line: line == "uciok")
		assert "id name Chess Engine" in handshake
		uci.send("setoption name OwnBook value false")
		uci.send("position startpos")
		uci.send("go infinite")
		uci.send("isready")
		assert uci.read_until(lambda line: line == "readyok")
		assert uci.read_until(lambda line: line.startswith("info depth "))
		uci.send("stop")
		result = uci.read_until(lambda line: line.startswith("bestmove "))
		bestmove = next(line for line in result if line.startswith("bestmove "))
		assert len(bestmove.split()[1]) in (4, 5)

		uci.send("position startpos")
		uci.send("go depth 1 searchmoves e2e4")
		result = uci.read_until(lambda line: line.startswith("bestmove "))
		bestmove = next(line for line in result if line.startswith("bestmove "))
		assert bestmove == "bestmove e2e4"

		uci.send("position fen 7k/6Q1/6K1/8/8/8/8/8 b - - 0 1")
		uci.send("go infinite")
		uci.send("isready")
		assert uci.read_until(lambda line: line == "readyok")
		uci.send("stop")
		result = uci.read_until(lambda line: line.startswith("bestmove "))
		bestmove = next(line for line in result if line.startswith("bestmove "))
		assert bestmove == "bestmove 0000"
	finally:
		uci.close()
