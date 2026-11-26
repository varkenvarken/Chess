import pytest
from fastapi.testclient import TestClient

from engine.data import ChessBoard
from server import main


@pytest.fixture
def started_board() -> ChessBoard:
	board = ChessBoard()
	board.start()
	return board


@pytest.fixture
def api_client():
	main.games.clear()
	main.game_slugs.clear()
	try:
		with TestClient(main.app) as client:
			yield client
	finally:
		main.games.clear()
		main.game_slugs.clear()
