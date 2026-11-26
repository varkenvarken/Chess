from pathlib import Path
from uuid import uuid4

from coolname import generate_slug
from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field as PydanticField

from engine.config import DEFAULT_MAX_DEPTH, DEFAULT_TIME_LIMIT
from engine.core import ChessEngine
from engine.data import Game, Move, PieceType, Side


FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend" / "html"

app = FastAPI(title="Chess")
games: dict[str, Game] = {}
game_slugs: dict[str, str] = {}
engine = ChessEngine(
    max_depth=DEFAULT_MAX_DEPTH,
    time_limit=DEFAULT_TIME_LIMIT,
)


class MoveRequest(BaseModel):
    """Carry a player's move in Universal Chess Interface notation."""

    move: str


class NewGameRequest(BaseModel):
    """Configure a new game's side and search limits."""

    side: Side = Side.white
    max_depth: int = PydanticField(default=DEFAULT_MAX_DEPTH, ge=1)
    time_limit: float = PydanticField(default=DEFAULT_TIME_LIMIT, gt=0)


def game_state(game_id: str, game: Game) -> dict:
    """Build the API representation of a game's current state."""
    with game.state_lock:
        return {
            "id": game_id,
            "slug": game_slugs[game_id],
            "player_side": game.player_side.value,
            "board": {
                field.name: {
                    "side": piece.side.value,
                    "piece": piece.piece.value,
                    "moved": piece.moved,
                    "special": piece.special,
                }
                for field, piece in game.board.board.items()
            },
            "side_to_move": game.side_to_move.value,
            "move_history": game.move_history.copy(),
            "engine_thinking": game.engine_thinking,
            "terminal_result": game.terminal_result,
            "max_depth": game.max_depth,
            "time_limit": game.time_limit,
            "last_machine_move_metrics": (
                {
                    "time_seconds": game.last_machine_move_metrics.time_seconds,
                    "positions_evaluated": game.last_machine_move_metrics.positions_evaluated,
                    "max_depth": game.last_machine_move_metrics.max_depth,
                }
                if game.last_machine_move_metrics is not None
                else None
            ),
        }


def play_engine_move(game: Game, side: Side) -> None:
    """Choose and apply the engine's move, or record the game result."""
    engine_move = engine.choose_move(
        game.board, side, max_depth=game.max_depth, time_limit=game.time_limit
    )
    if engine_move is None:
        with game.state_lock:
            if engine.is_checkmate(game.board, side):
                game.terminal_result = "0-1" if side is Side.white else "1-0"
                game.move_history.append(game.terminal_result)
            elif engine.is_stalemate(game.board, side):
                game.terminal_result = "1/2-1/2"
                game.move_history.append(game.terminal_result)
        return
    with game.state_lock:
        game.last_machine_move_metrics = engine.last_metrics
        game.board.apply(engine_move)
        promotion = engine_move.promotion.value.lower(
        ) if engine_move.promotion is not None else ""
        next_side = Side.black if side is Side.white else Side.white
        move_notation = f"{engine_move.start.name}{engine_move.end.name}{promotion}"
        if engine.is_checkmate(game.board, next_side):
            move_notation += "#"
            game.terminal_result = "1-0" if next_side is Side.black else "0-1"
        elif engine.is_stalemate(game.board, next_side):
            game.terminal_result = "1/2-1/2"
        game.move_history.append(move_notation)
        game.side_to_move = next_side


def complete_engine_turn(game: Game, side: Side) -> None:
    """Complete an engine move and clear the engine-thinking state."""
    try:
        play_engine_move(game, side)
    finally:
        with game.state_lock:
            game.engine_thinking = False


def get_game(game_id: str) -> Game:
    """Retrieve an active game or report that it does not exist."""
    game = games.get(game_id)
    if game is None:
        raise HTTPException(status_code=404, detail="Game not found")
    return game


@app.post("/api/games", status_code=201)
def new_game(request: NewGameRequest | None = None) -> dict:
    """Create a game with the requested settings and return its state."""
    game_id = str(uuid4())
    game_slugs[game_id] = generate_slug(2)
    settings = request or NewGameRequest()
    game = Game(
        settings.side,
        max_depth=settings.max_depth,
        time_limit=settings.time_limit,
    )
    games[game_id] = game
    if game.player_side is Side.black:
        play_engine_move(game, Side.white)
    return game_state(game_id, game)


@app.get("/api/games/{game_id}")
def get_game_state(game_id: str) -> dict:
    """Return the current state of an existing game."""
    return game_state(game_id, get_game(game_id))


@app.post("/api/games/{game_id}/moves")
def process_move(game_id: str, request: MoveRequest, background_tasks: BackgroundTasks) -> dict:
    """Validate and apply a player's move, then schedule the engine response."""
    game = get_game(game_id)
    with game.state_lock:
        if game.terminal_result is not None:
            raise HTTPException(
                status_code=409, detail="The game is already over")
        if game.side_to_move is not game.player_side:
            raise HTTPException(
                status_code=409, detail="It is not the player's turn")
        try:
            move = Move.from_string(request.move)
        except (KeyError, ValueError):
            raise HTTPException(
                status_code=422, detail="Move must be valid UCI notation") from None

        piece = game.board[move.start]
        if piece is None:
            raise HTTPException(
                status_code=409, detail="No piece on the starting square")
        if piece.side is not game.side_to_move:
            raise HTTPException(
                status_code=409, detail="It is not that piece's turn")
        if move.start == move.end:
            raise HTTPException(
                status_code=422, detail="Start and destination must differ")

        destination_piece = game.board[move.end]
        if destination_piece is not None and destination_piece.side is piece.side:
            raise HTTPException(
                status_code=409, detail="Destination contains your own piece")

        final_rank = 7 if piece.side is Side.white else 0
        reaches_promotion_rank = piece.piece is PieceType.P and move.end.value[1] == final_rank
        if reaches_promotion_rank != (move.promotion is not None):
            raise HTTPException(
                status_code=422, detail="A pawn reaching the final rank must specify a promotion")
        if move.promotion is not None and piece.piece is not PieceType.P:
            raise HTTPException(
                status_code=422, detail="Only a pawn can be promoted")
        if not engine.is_move_valid(game.board, move, piece.side):
            raise HTTPException(status_code=409, detail="Illegal move")

        game.board.apply(move)
        game.move_history.append(request.move.lower())
        engine_side = Side.black if game.player_side is Side.white else Side.white
        game.side_to_move = engine_side
        game.engine_thinking = True
        state = game_state(game_id, game)

    background_tasks.add_task(complete_engine_turn, game, engine_side)
    return state


@app.get("/", include_in_schema=False)
def frontend() -> FileResponse:
    """Serve the chess interface's main HTML page."""
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> FileResponse:
    """Serve the pawn SVG for clients that request the conventional favicon path."""
    return FileResponse(FRONTEND_DIR / "images" / "pawn.svg", media_type="image/svg+xml")


app.mount("/css", StaticFiles(directory=FRONTEND_DIR / "css"), name="css")
app.mount("/javascript", StaticFiles(directory=FRONTEND_DIR /
          "javascript"), name="javascript")
app.mount("/images", StaticFiles(directory=FRONTEND_DIR / "images"), name="images")
