# Chess

[![Tests](https://github.com/varkenvarken/Chess/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/varkenvarken/Chess/actions/workflows/tests.yml)
![Coverage](./coverage.svg)

## Run

```bash
uvicorn --port 8087 server.main:app

python -m profiling.sampling run --mode=cpu -a -o profile.bin --binary -m uvicorn --port 8088 server.main:app
python -m profiling.sampling replay --pstats profile.bin
```

For profiling an engine-vs-engine game, run:

```bash
python runengine.py --plies 8
CHESS_ENGINE_MAX_DEPTH=10 CHESS_ENGINE_TIME_LIMIT=10 python -m profiling.sampling run --mode=cpu -a -o profile.bin --binary runengine.py --plies 8
python -m profiling.sampling replay --pstats profile.bin
```

The script plays up to the requested number of half-moves, printing each move and its search metrics. It uses `CHESS_ENGINE_MAX_DEPTH` and `CHESS_ENGINE_TIME_LIMIT` for the same defaults as the server. Pass `--no-opening-book` to make it search every move; `--plys` is also accepted as an alias for `--plies`.

Alternatively, for line-by-line profiling decorate interesting function with @profile and use:
```bash
CHESS_ENGINE_MAX_DEPTH=10 CHESS_ENGINE_TIME_LIMIT=1 LINE_PROFILE=1 python runengine.py --no-opening-book --plies 8
python -m line_profiler -rtmz profile_output.lprof
```

```bash
python -m cProfile -o /tmp/chess-search-profile.out -m scripts.benchmark_search --depth 3 --repeats 1 --warmups 1
```

## UCI engine

The separate UCI application reuses the core engine and can be launched with
`python -m uci`. For a local match between two engine instances, run
`python scripts/uci_match.py`. See the [UCI user manual](./uci-manual.md) for
usage and [implementation details](./uci-implementation.md) for protocol and
search behavior.

When starting a game, set its search time limit (seconds) and maximum depth in the interface. Leave either field blank to use `CHESS_ENGINE_TIME_LIMIT` (default `1.0`) or `CHESS_ENGINE_MAX_DEPTH` (default `3`). The `POST /api/games` endpoint accepts the same settings as `time_limit` and `max_depth`.

The engine loads its short opening book from [engine/opening_book.txt](./engine/opening_book.txt) at startup. Each line names an opening and lists its moves in UCI coordinate notation; the engine randomly selects a legal book continuation and returns to search once the position is no longer in the book.

### Testing with a GUI that talks UCI

```bash
cd ~/Downloads/PythonEasyChessGUI/Python-Easy-Chess-GUI-2.9.0
../bin/python python_easy_chess_gui.py
```

## Tests

Install the test dependencies and run the suite with:

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
```

The benchmark runs as part of the full suite and can also be run alone with
`python -m pytest -m benchmark`. It disables the opening book so all plies
exercise search. Each successful run appends its commit hash and search metrics
to [benchmark.md](./benchmark.md). The coverage badge measures
`engine/` and `server/` and is refreshed by the push workflow. VS Code is
configured to discover tests in `tests/` with pytest.

## TODO

- [x] quick return on move so we see our own move immediately on the board, then polling game status every second to see if machine side responded

- [x] record search time, positions evaluated, and maximum depth for the last machine move; expose and display those metrics in game state

- [x] options to let the user limit the max depth and evaluation time in the frontend when creating a new game

- [x] frontend: option to specify promotion piece when moving a pawn to the last rank

- [x] frontend: list of moves should be a scrolling panel

- [x] core: stale mate detection, both by having no moves that leave the king safe, or based on repeated same positions

- [x] core: tiny opening book, just a few openings along the center, and just a few plies deep. For this we should have a way to hash the current board state, find possible moves, and select one at random.

- [x] core + front-end: mate detection. If the machine does not have a valid move and the King is in check, it is a mate. If the side that has to move is white it should return a move '0-1' signalling defeat. If the side that has to move is black it should signal '1-0'. In the front end, upon receiving such a move , text should be shown white wins or black wins accordingly.

