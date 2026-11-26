from unittest.mock import Mock

import pytest

from engine.data import Field, Game, Move, Piece, PieceType, Side
from server import main


def test_create_and_fetch_game(api_client):
	created = api_client.post("/api/games")

	assert created.status_code == 201
	state = created.json()
	assert state["id"]
	assert len(state["slug"].split("-")) == 2
	assert state["player_side"] == Side.white.value
	assert state["side_to_move"] == Side.white.value
	assert len(state["board"]) == 32
	assert state["max_depth"] == main.DEFAULT_MAX_DEPTH
	assert state["time_limit"] == main.DEFAULT_TIME_LIMIT
	assert state["last_machine_move_metrics"] is None

	fetched = api_client.get(f"/api/games/{state['id']}")

	assert fetched.status_code == 200
	assert fetched.json() == state


def test_create_game_validates_search_settings(api_client):
	assert api_client.post("/api/games", json={"max_depth": 0}).status_code == 422
	assert api_client.post("/api/games", json={"time_limit": 0}).status_code == 422
	assert api_client.post("/api/games", json={"side": "blue"}).status_code == 422


def test_get_unknown_game_returns_404(api_client):
	response = api_client.get("/api/games/missing")

	assert response.status_code == 404
	assert response.json()["detail"] == "Game not found"


def test_valid_player_move_runs_engine_turn(api_client):
	game = api_client.post(
		"/api/games",
		json={"max_depth": 1, "time_limit": 5},
	).json()

	response = api_client.post(f"/api/games/{game['id']}/moves", json={"move": "e2e4"})

	assert response.status_code == 200
	assert response.json()["engine_thinking"] is True
	assert response.json()["side_to_move"] == Side.black.value
	assert response.json()["move_history"] == ["e2e4"]

	state = api_client.get(f"/api/games/{game['id']}").json()
	assert state["engine_thinking"] is False
	assert state["side_to_move"] == Side.white.value
	assert len(state["move_history"]) == 2
	assert state["last_machine_move_metrics"] is not None
	assert state["board"]["e4"]["piece"] == PieceType.P.value


def test_rejects_malformed_or_illegal_moves(api_client):
	game_id = api_client.post("/api/games").json()["id"]

	assert api_client.post(f"/api/games/{game_id}/moves", json={"move": "bad"}).status_code == 422
	assert api_client.post(f"/api/games/{game_id}/moves", json={"move": "e2e5"}).status_code == 409
	assert api_client.post(f"/api/games/{game_id}/moves", json={"move": "e3e4"}).status_code == 409
	assert api_client.post(f"/api/games/{game_id}/moves", json={"move": "a7a6"}).status_code == 409
	assert api_client.post(f"/api/games/{game_id}/moves", json={"move": "a2a8"}).status_code == 422


def test_rejects_moves_when_it_is_not_the_players_turn(api_client, monkeypatch):
	def skip_engine_turn(game, side):
		assert game.engine_thinking
		assert side is Side.black

	monkeypatch.setattr(main, "complete_engine_turn", skip_engine_turn)
	game_id = api_client.post("/api/games").json()["id"]

	assert api_client.post(f"/api/games/{game_id}/moves", json={"move": "e2e4"}).status_code == 200
	response = api_client.post(f"/api/games/{game_id}/moves", json={"move": "e7e5"})

	assert response.status_code == 409
	assert response.json()["detail"] == "It is not the player's turn"


def test_black_player_game_starts_with_engine_move(api_client, monkeypatch):
	def play_white_move(game, side):
		assert side is Side.white
		move = Move.from_string("e2e4")
		game.board.apply(move)
		game.move_history.append("e2e4")
		game.side_to_move = Side.black

	monkeypatch.setattr(main, "play_engine_move", play_white_move)

	response = api_client.post("/api/games", json={"side": Side.black.value})

	assert response.status_code == 201
	assert response.json()["player_side"] == Side.black.value
	assert response.json()["side_to_move"] == Side.black.value
	assert response.json()["move_history"] == ["e2e4"]
	assert response.json()["engine_thinking"] is False
	assert response.json()["board"]["e4"]["piece"] == PieceType.P.value


@pytest.mark.parametrize(
	("side", "position", "result"),
	[
		(
			Side.black,
			{
				Field.h8: Piece(Side.black, PieceType.K),
				Field.f6: Piece(Side.white, PieceType.K),
				Field.g7: Piece(Side.white, PieceType.Q),
			},
			"1-0",
		),
		(
			Side.white,
			{
				Field.h1: Piece(Side.white, PieceType.K),
				Field.f3: Piece(Side.black, PieceType.K),
				Field.g2: Piece(Side.black, PieceType.Q),
			},
			"0-1",
		),
	],
)
def test_engine_checkmate_appends_the_winning_result(side, position, result):
	game = Game(Side.white if side is Side.black else Side.black)
	game.board.board = position
	game.side_to_move = side

	main.play_engine_move(game, side)

	assert game.move_history == [result]
	assert game.terminal_result == result


def test_engine_stalemate_appends_draw_result():
	game = Game(Side.white)
	game.board.board = {
		Field.h8: Piece(Side.black, PieceType.K),
		Field.f7: Piece(Side.white, PieceType.K),
		Field.g6: Piece(Side.white, PieceType.Q),
	}
	game.side_to_move = Side.black

	main.play_engine_move(game, Side.black)

	assert game.move_history == ["1/2-1/2"]
	assert game.terminal_result == "1/2-1/2"


@pytest.mark.parametrize(
	("side", "position", "move", "next_side"),
	[
		(
			Side.black,
			{
				Field.h1: Piece(Side.white, PieceType.K),
				Field.f3: Piece(Side.black, PieceType.K),
				Field.g3: Piece(Side.black, PieceType.Q),
			},
			"g3g2",
			Side.white,
		),
		(
			Side.white,
			{
				Field.h8: Piece(Side.black, PieceType.K),
				Field.f6: Piece(Side.white, PieceType.K),
				Field.g6: Piece(Side.white, PieceType.Q),
			},
			"g6g7",
			Side.black,
		),
	],
)
def test_engine_mating_move_appends_hashmark(monkeypatch, side, position, move, next_side):
	game = Game(Side.white if side is Side.black else Side.black, max_depth=1, time_limit=1)
	game.board.board = position
	game.side_to_move = side
	main.engine.choose_move(game.board, side, max_depth=1, time_limit=1)
	monkeypatch.setattr(
		main.engine,
		"choose_move",
		Mock(return_value=Move.from_string(move)),
	)

	main.play_engine_move(game, side)

	assert game.move_history == [f"{move}#"]
	assert game.side_to_move is next_side
