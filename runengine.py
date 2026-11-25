import argparse

from engine.config import DEFAULT_MAX_DEPTH, DEFAULT_TIME_LIMIT
from engine.core import ChessEngine
from engine.data import ChessBoard, Side


def positive_int(value: str) -> int:
	try:
		plies = int(value)
	except ValueError as error:
		raise argparse.ArgumentTypeError("must be a positive integer") from error
	if plies < 1:
		raise argparse.ArgumentTypeError("must be at least 1")
	return plies


def run_game(plies: int, *, use_opening_book: bool = True) -> int:
	board = ChessBoard()
	board.start()
	engine = ChessEngine(
		max_depth=DEFAULT_MAX_DEPTH,
		time_limit=DEFAULT_TIME_LIMIT,
		use_opening_book=use_opening_book,
	)
	side = Side.white
	played_plies = 0

	print(
		f"Computer game: up to {plies} plies "
		f"(max depth {engine.max_depth}, time limit {engine.time_limit:g}s per move)"
	)
	for ply in range(1, plies + 1):
		move = engine.choose_move(board, side)
		if move is None:
			print(f"Stopped after {played_plies} plies: {side.value} has no legal move.")
			break

		metrics = engine.last_metrics
		board.apply(move)
		promotion = move.promotion.value.lower() if move.promotion is not None else ""
		uci_move = f"{move.start.name}{move.end.name}{promotion}"
		print(
			f"{ply}. {side.value} {uci_move} "
			f"{metrics.time_seconds:.3f}s, {metrics.positions_evaluated} positions, "
			f"depth {metrics.max_depth}"
		)
		played_plies += 1
		side = Side.black if side is Side.white else Side.white
	else:
		print(f"Completed {played_plies} plies.")

	return played_plies


def main() -> None:
	parser = argparse.ArgumentParser(description="Run a computer-vs-computer chess game.")
	parser.add_argument(
		"--plies",
		"--plys",
		dest="plies",
		type=positive_int,
		required=True,
		help="number of half-moves to play",
	)
	parser.add_argument(
		"--no-opening-book",
		action="store_true",
		help="disable the opening book and search every move",
	)
	args = parser.parse_args()
	run_game(args.plies, use_opening_book=not args.no_opening_book)


if __name__ == "__main__":
	main()
