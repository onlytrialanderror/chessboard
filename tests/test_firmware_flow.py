import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path
from textwrap import dedent

ROOT = Path(__file__).resolve().parents[1]


class StoreMoveTests(unittest.TestCase):
    def test_clock_increment_and_online_commit(self):
        source = (ROOT / "chessboard.yaml").read_text()
        script = source.split("  - id: store_move\n", 1)[1].split("\n  - id:", 1)[0]
        action = dedent(script.split("      - lambda: |-\n", 1)[1])
        test = r"""
#include <cassert>

#include "chessboard_logic.h"

#define id(name) name
bool move_to_store_flag = true, valid_move = true, game_running = true, game_finished = false;
bool lichess_game_running = false, lichess_snapshot_ready = true, white_to_move = true;
int halfmove_or_capture_counter = 0, fen_fullmove_number = 1, halfmove_counter = 0;
const int time_control_increment = 10;
uint32_t clock_white_ms = 899000, clock_black_ms = 900000, clock_updated_at = 0;
uint32_t millis() { return 1000; }

const std::string current_move_uci = "e2e4";
std::string lichess_pending_move, last_move_white, last_move_black;
const std::string fen_position_current_string =
    "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1";
std::string fen_position_previous_string;
std::vector<std::string> fen_position_history, lichess_played_moves, lichess_server_moves;
std::array<int, 64> raw_position_last_valid{}, raw_position_previous{};
std::array<char, 71> fen_position_current{}, fen_position_previous{};
int written_pgn_moves = 0;

struct EmptyScript {
    void execute() {}
    void update() {}
} settle_clock, update_fen_additional_fields, fen_array_to_string, reset_validator_flags,
  led_all_turn_off, fen_position_previous_string_sensor, update_number_of_queens,
  timer_white, timer_black, oled_show_page_clock, update_chess_board, last_move_pgn_sensor;
struct { void execute(bool) {} } lichess_show_next_move;
struct { void execute(std::string, std::string) {} } inform_game_over;
struct { void execute() { ++written_pgn_moves; } } update_pgn_history;
struct { void execute() { lichess_pending_move = current_move_uci; } } lichess_make_move;

void store_move(std::string result) {
ACTION
}

int main() {
    store_move("");
    assert(clock_white_ms == 909000 && clock_black_ms == 900000);
    assert(!white_to_move && halfmove_counter == 1 && written_pgn_moves == 1);

    lichess_game_running = true;
    white_to_move = true;
    halfmove_counter = written_pgn_moves = 0;
    fen_position_previous_string.clear();
    move_to_store_flag = true;
    store_move("");
    assert(lichess_pending_move == "e2e4" && lichess_played_moves.empty());
    assert(white_to_move && halfmove_counter == 0 && written_pgn_moves == 0);
    assert(fen_position_previous_string.empty());

    move_to_store_flag = true;
    store_move("");
    assert(written_pgn_moves == 0);

    lichess_pending_move.clear();
    lichess_server_moves = {"d2d4"};
    move_to_store_flag = true;
    store_move("");
    assert(written_pgn_moves == 0);

    lichess_server_moves = {"e2e4"};
    move_to_store_flag = true;
    store_move("");
    assert(lichess_played_moves == lichess_server_moves);
    assert(!white_to_move && halfmove_counter == 1 && written_pgn_moves == 1);
    assert(fen_position_previous_string == fen_position_current_string);
    assert(clock_white_ms == 909000 && clock_black_ms == 900000);
}
"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "store_move.cpp"
            path.write_text(test.replace("ACTION", action))
            executable = path.with_suffix("")
            compiler = shlex.split(os.environ.get("CXX", "g++"))
            subprocess.run(
                compiler + ["-std=c++17", "-I", str(ROOT), str(path), "-o", str(executable)],
                check=True,
            )
            subprocess.run([executable], check=True)


if __name__ == "__main__":
    unittest.main()
