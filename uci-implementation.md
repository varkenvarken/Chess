# UCI implementation

The `uci` package is a second command-line application over the existing
`engine.ChessEngine` and board model. Start it with `python -m uci`; it reads
newline-delimited UCI commands from standard input and writes protocol output
only to standard output.

## Search and protocol flow

The command loop remains on the input thread while each `go` search runs on a
worker thread. This keeps `isready`, `stop`, and `quit` responsive during
search. Searches use a `threading.Event` checked at the engine's search-node
boundaries. On cancellation, iterative deepening returns the best move from
the last completed depth (or a legal fallback if none completed); the worker
emits one `bestmove` for each `go`.
Completed iterations stream `info depth` lines through the engine's progress
callback. Output writes are synchronized between the worker and command loop.

`position startpos` and six-field `position fen` commands are supported,
including move lists, castling rights, en-passant state, and standard `n`
promotion notation. UCI time controls, `movetime`, `depth`, `infinite`,
`ponder`/`ponderhit`, and `searchmoves` are translated into the engine's search
limits. Search is cooperatively stopped; the core engine is not forcibly
interrupted mid-instruction.

The supported options are `Max Depth`, `Move Overhead`, and `OwnBook`.
Unknown UCI commands/options are ignored. Invalid positions or settings are
reported with `info string`.

Command handling follows the
[UCI protocol specification](https://www.wbec-ridderkerk.nl/html/UCIProtocol.html).

## Tests

The protocol suite covers FEN state, standard move notation, cooperative
cancellation, command responsiveness while searching, and streamed output:

```bash
python -m pytest tests/test_uci.py
```
