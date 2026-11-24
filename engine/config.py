import os


DEFAULT_MAX_DEPTH = int(os.getenv("CHESS_ENGINE_MAX_DEPTH", "3"))
DEFAULT_TIME_LIMIT = float(os.getenv("CHESS_ENGINE_TIME_LIMIT", "1.0"))
