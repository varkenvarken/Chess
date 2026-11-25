"""Repeatable fixed-position search benchmark (independent of the opening book).

Run from the repository root, for example:
    python scripts/benchmark_search.py --depth 4 --repeats 5

The reported nodes/second uses process CPU time, so it is less sensitive to
other processes than wall-clock throughput. Search output is suppressed to
avoid terminal I/O dominating the measurement.
"""

from __future__ import annotations

import argparse
import os
import statistics
import sys
from contextlib import redirect_stdout
from time import perf_counter, process_time

from engine.core import ChessEngine
from engine.data import ChessBoard, Field, Move, Piece, PieceType, Side


def positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be a positive integer") from error
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return parsed


def fixed_positions() -> list[tuple[str, ChessBoard, Side]]:
    """Return reproducible start and developed positions outside book dependence."""
    starting = ChessBoard()
    starting.start()

    developed = ChessBoard()
    developed.start()
    # A fixed legal opening sequence takes the position beyond book-only search.
    for notation in ("e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6", "b5a4", "g8f6"):
        developed.apply(Move.from_string(notation))

    endgame = ChessBoard()
    endgame.board = {
        Field.e4: Piece(Side.white, PieceType.K, moved=True),
        Field.e5: Piece(Side.white, PieceType.P, moved=True),
        Field.e6: Piece(Side.black, PieceType.K, moved=True),
        Field.d5: Piece(Side.black, PieceType.P, moved=True),
        Field.h1: Piece(Side.white, PieceType.R, moved=True),
        Field.h8: Piece(Side.black, PieceType.R, moved=True),
    }

    return [
        ("starting position", starting, Side.white),
        ("developed position", developed, Side.white),
        ("rook endgame", endgame, Side.white),
    ]


def median(values: list[float]) -> float:
    return statistics.median(values)


def run_benchmark(depth: int, repeats: int, warmups: int) -> None:
    positions = fixed_positions()
    # A generous limit ensures the benchmark is depth-limited, not time-limited.
    engine = ChessEngine(max_depth=depth, time_limit=3600.0)
    # The starting position is normally an opening-book hit; disable the book so
    # every case measures the same search path on every run.
    engine._opening_book.clear()

    print(f"Python: {sys.version.split()[0]}")
    print(f"Depth: {depth}; measured repeats: {repeats}; warmups: {warmups}")
    print("Opening book: disabled; nodes/second is based on process CPU time")
    print()

    with open(os.devnull, "w", encoding="utf-8") as sink, redirect_stdout(sink):
        for _ in range(warmups):
            for _, board, side in positions:
                engine.choose_move(board, side, max_depth=depth, time_limit=3600.0)

        case_samples: dict[str, list[tuple[int, float, float]]] = {
            name: [] for name, _, _ in positions
        }
        whole_run_samples: list[tuple[int, float, float]] = []

        for _ in range(repeats):
            run_nodes = 0
            run_cpu = 0.0
            run_wall = 0.0
            for name, board, side in positions:
                cpu_before = process_time()
                wall_before = perf_counter()
                engine.choose_move(board, side, max_depth=depth, time_limit=3600.0)
                wall = perf_counter() - wall_before
                cpu = process_time() - cpu_before
                nodes = engine.last_metrics.positions_evaluated
                case_samples[name].append((nodes, cpu, wall))
                run_nodes += nodes
                run_cpu += cpu
                run_wall += wall
            whole_run_samples.append((run_nodes, run_cpu, run_wall))

    print("Per-position medians across measured repeats:")
    for name, samples in case_samples.items():
        nodes = int(median([float(sample[0]) for sample in samples]))
        cpu = median([sample[1] for sample in samples])
        wall = median([sample[2] for sample in samples])
        nps = nodes / cpu if cpu else float("inf")
        print(
            f"  {name}: {nodes:,} nodes; CPU {cpu:.6f}s; wall {wall:.6f}s; "
            f"{nps:,.0f} nodes/CPU-second"
        )

    nodes = int(median([float(sample[0]) for sample in whole_run_samples]))
    cpu = median([sample[1] for sample in whole_run_samples])
    wall = median([sample[2] for sample in whole_run_samples])
    nps = nodes / cpu if cpu else float("inf")
    print("\nAll positions, median per complete measured run:")
    print(f"  Positions evaluated: {nodes:,}")
    print(f"  Total CPU time:      {cpu:.6f}s")
    print(f"  Total wall time:     {wall:.6f}s")
    print(f"  CPU throughput:      {nps:,.0f} nodes/CPU-second")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--depth", type=positive_int, default=4, help="fixed search depth (default: 4)")
    parser.add_argument("--repeats", type=positive_int, default=5, help="measured runs (default: 5)")
    parser.add_argument("--warmups", type=positive_int, default=1, help="warmup runs (default: 1)")
    args = parser.parse_args()
    run_benchmark(args.depth, args.repeats, args.warmups)


if __name__ == "__main__":
    main()
