# UCI engine manual

## Run the engine

From the repository root, start the UCI application with:

```bash
python -m uci
```

The program waits for UCI commands on standard input. It can be configured in
an engine-capable chess GUI by pointing the GUI at the repository's Python
executable and using `-m uci` as its arguments. The engine supports standard
UCI coordinate moves, FEN positions, clock controls, and `stop`.

Available options:

- **Max Depth**: maximum iterative-deepening depth (default:
  `CHESS_ENGINE_MAX_DEPTH`, normally 3).
- **Move Overhead**: milliseconds reserved when allocating time from a clock
  (default 10).
- **OwnBook**: allow the built-in opening book (default enabled).

The default clock allocation uses `CHESS_ENGINE_TIME_LIMIT` (normally 1
second) when the GUI does not supply a clock or `movetime`.

## Local engine match

Run two instances of this UCI application against each other:

```bash
python scripts/uci_match.py --plies 20 --movetime 250
```

`--plies` counts half-moves; `--movetime` is milliseconds per move. The match
stops early if the engine reports no legal move. To run the local test suite:

```bash
python -m pytest tests/test_uci.py
```

This adds a local UCI executable and match runner; it does not itself configure
or connect a Lichess bot account.
