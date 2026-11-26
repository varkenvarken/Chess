import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
BENCHMARK_FILE = ROOT / "benchmark.md"
PLIES = 20
MAX_DEPTH = 10
TIME_LIMIT = 2
MOVE_RESULT = re.compile(
	r"^(?P<ply>\d+)\.\s+\S+\s+[a-h][1-8][a-h][1-8][rkbq]?\s+"
	r"(?P<seconds>\d+(?:\.\d+)?)s,\s+(?P<positions>\d+)\s+positions,\s+depth\s+(?P<depth>\d+)$"
)

@pytest.mark.skip(reason="biased benchmark skipped")
@pytest.mark.benchmark
def test_runengine_benchmark_records_completed_game_metrics():
	environment = os.environ.copy()
	environment["CHESS_ENGINE_MAX_DEPTH"] = str(MAX_DEPTH)
	environment["CHESS_ENGINE_TIME_LIMIT"] = str(TIME_LIMIT)
	result = subprocess.run(
		[sys.executable, "runengine.py", "--plies", str(PLIES), "--no-opening-book"],
		cwd=ROOT,
		env=environment,
		capture_output=True,
		text=True,
		timeout=90,
		check=False,
	)
	assert result.returncode == 0, f"runengine.py failed:\n{result.stdout}\n{result.stderr}"
	assert f"Completed {PLIES} plies." in result.stdout, result.stdout

	ply_results = [
		{
			"ply": int(match["ply"]),
			"positions": int(match["positions"]),
			"depth": int(match["depth"]),
		}
		for line in result.stdout.splitlines()
		if (match := MOVE_RESULT.fullmatch(line)) is not None
	]
	assert [result["ply"] for result in ply_results] == list(range(1, PLIES + 1)), result.stdout
	assert all(result["positions"] > 0 for result in ply_results), (
		"Expected every ply to use search with the opening book disabled"
	)
	assert all(
		(result["positions"] == 0 and result["depth"] == 0)
		or (result["positions"] > 0 and 1 <= result["depth"] <= MAX_DEPTH)
		for result in ply_results
	)

	commit_hash = subprocess.run(
		["git", "rev-parse", "HEAD"],
		cwd=ROOT,
		capture_output=True,
		text=True,
		check=True,
	).stdout.strip()
	total_positions = sum(result["positions"] for result in ply_results)
	average_positions = total_positions / PLIES
	average_depth = sum(result["depth"] for result in ply_results) / PLIES
	timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
	report = (
		f"\n## Benchmark {timestamp}\n\n"
		f"- Commit: `{commit_hash}`\n"
		f"- Maximum depth: {MAX_DEPTH}\n"
		f"- Time limit per ply: {TIME_LIMIT} seconds\n"
		f"- Completed plies: {PLIES}\n"
		f"- Total positions examined: {total_positions}\n"
		f"- Average positions per ply: {average_positions:.2f}\n"
		f"- Average depth reached per ply: {average_depth:.2f}\n"
	)
	with BENCHMARK_FILE.open("a", encoding="utf-8") as benchmark_file:
		benchmark_file.write(report)
