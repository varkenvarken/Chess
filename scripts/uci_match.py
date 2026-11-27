"""Play two local instances of the UCI engine against each other."""

import argparse
import os
import selectors
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def positive_int(value: str) -> int:
	try:
		result = int(value)
	except ValueError as error:
		raise argparse.ArgumentTypeError("must be a positive integer") from error
	if result < 1:
		raise argparse.ArgumentTypeError("must be a positive integer")
	return result


class EngineProcess:
	def __init__(self) -> None:
		self.process = subprocess.Popen(
			[sys.executable, "-m", "uci"],
			cwd=ROOT,
			stdin=subprocess.PIPE,
			stdout=subprocess.PIPE,
			stderr=None,
			bufsize=0,
		)
		self.selector = selectors.DefaultSelector()
		self.selector.register(self.process.stdout, selectors.EVENT_READ)
		self.buffer = b""
		self.send("uci")
		self.wait_for("uciok")
		self.send("isready")
		self.wait_for("readyok")

	def send(self, command: str) -> None:
		self.process.stdin.write(f"{command}\n".encode())

	def read_line(self, timeout: float) -> str:
		while b"\n" not in self.buffer:
			if not self.selector.select(timeout):
				raise TimeoutError("UCI engine did not respond in time")
			chunk = os.read(self.process.stdout.fileno(), 4096)
			if not chunk:
				raise RuntimeError("UCI engine exited unexpectedly")
			self.buffer += chunk
		line, self.buffer = self.buffer.split(b"\n", 1)
		return line.decode().strip()

	def wait_for(self, prefix: str, timeout: float = 10) -> str:
		while True:
			line = self.read_line(timeout)
			if line == prefix or line.startswith(f"{prefix} "):
				return line

	def close(self) -> None:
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


def play_match(plies: int, movetime_ms: int) -> list[str]:
	engines = (EngineProcess(), EngineProcess())
	moves: list[str] = []
	try:
		for ply in range(plies):
			engine = engines[ply % 2]
			engine.send(f"position startpos moves {' '.join(moves)}".rstrip())
			engine.send(f"go movetime {movetime_ms}")
			response = engine.wait_for("bestmove", timeout=max(10, movetime_ms / 1000 + 5))
			move = response.split()[1]
			if move == "0000":
				print(f"Game ended after {len(moves)} plies.")
				break
			moves.append(move)
			print(f"{len(moves)}. {move}")
		else:
			print(f"Completed {len(moves)} plies.")
		return moves
	finally:
		for engine in engines:
			engine.close()


def main() -> None:
	parser = argparse.ArgumentParser(description="Run two UCI engine instances against each other.")
	parser.add_argument("--plies", type=positive_int, default=20, help="number of half-moves to play")
	parser.add_argument(
		"--movetime",
		type=positive_int,
		default=250,
		help="search time per move for each engine, in milliseconds",
	)
	args = parser.parse_args()
	play_match(args.plies, args.movetime)


if __name__ == "__main__":
	main()
