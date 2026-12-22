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
        def action(script_id):
            script = source.split(f"  - id: {script_id}", 1)[1].split("\n  - id:", 1)[0]
            body = script.split("      - lambda: |-\n", 1)[1].split("\n  # Script:", 1)[0]
            return dedent(body)

        test = r"""
#include <cassert>

#include "chessboard_logic.h"

#define id(name) name
bool move_to_store_flag = false, game_running = true, game_finished = false;
bool lichess_game_running = false, lichess_snapshot_ready = true, lichess_restore_before_retry = false;
const int time_control_increment = 10;
uint32_t clock_white_ms = 899000, clock_black_ms = 900000, clock_updated_at = 0;
uint32_t millis() { return 1000; }

auto &game = chessboard_logic::game_position();
const std::string start_fen = chess_validator::to_fen_string(&game.committed);
const std::string e4_fen = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 1";
std::string lichess_pending_move, last_move_white, last_move_black, last_move_pgn;
std::vector<std::string> fen_position_history, lichess_played_moves, lichess_server_moves;
std::array<int, 64> raw_position_current{};
uint32_t loop_durations_hall[1]{}, loop_durations_calc[1]{};
int median_array_index = 0;
int written_pgn_moves = 0;

struct EmptyScript {
    void execute() {}
    void update() {}
} settle_clock, led_all_turn_off, fen_position_previous_string_sensor,
  timer_white, timer_black, oled_show_page_clock, update_chess_board, last_move_pgn_sensor,
  update_all_hall_sensors, update_raw_position_current, led_update_color_to_move,
  led_update_valid_move, clear_display_messages;
struct { void execute(bool) {} } lichess_show_next_move;
struct { void execute(std::string, std::string) {} } inform_game_over;
struct {
    void execute(bool white, int fullmove) {
        assert(fullmove == 1 && white == (written_pgn_moves == 0));
        ++written_pgn_moves;
    }
} update_pgn_history;
struct { void execute() { lichess_pending_move = game.preview->uci; } } lichess_make_move;
struct { void execute() { game.preview.reset(); } } clear_staged_move;

struct {
    void execute() {
        chess_validator::INVALID_REASON reason;
        game.preview = chessboard_logic::prepare_board_move(game.committed, raw_position_current,
            chessboard_logic::compare_board(game.committed, raw_position_current), 'q', {}, true, reason);
    }
} move_validator;

struct {
    void execute() {
STORE_ACTION
    }
} store_move;

void main_loop() {
LOOP_ACTION
}

void sense_move(const char *move, int color) {
    for (int square = 0; square < 64; ++square) {
        raw_position_current[square] = chessboard_logic::occupied_color(game.committed.map[square]);
    }
    raw_position_current[chess_validator::get_index_from_notation(move)] = 0;
    raw_position_current[chess_validator::get_index_from_notation(move + 2)] = color;
}

int main() {
    sense_move("d2d4", 1);
    main_loop();
    assert(game.preview && game.preview->uci == "d2d4" && written_pgn_moves == 0);

    // If the physical board changes after a button press, it needs a new confirmation.
    move_to_store_flag = true;
    sense_move("e2e4", 1);
    main_loop();
    assert(game.preview && game.preview->uci == "e2e4" && written_pgn_moves == 0);
    assert(chess_validator::to_fen_string(&game.committed) == start_fen);

    move_to_store_flag = true;
    main_loop();
    assert(clock_white_ms == 909000 && clock_black_ms == 900000);
    assert(!game.preview && last_move_pgn == "e4" && written_pgn_moves == 1);
    assert(chess_validator::to_fen_string(&game.committed) == e4_fen);

    sense_move("g8f6", -1);
    main_loop();
    move_to_store_flag = true;
    main_loop();
    assert(clock_white_ms == 909000 && clock_black_ms == 910000);
    assert(game.committed.move_counter == 2 && game.committed.half_move_clock == 1);
    assert(chessboard_logic::white_to_move(game.committed) && written_pgn_moves == 2);

    lichess_game_running = true;
    game.committed = chessboard_logic::starting_position();
    written_pgn_moves = 0;
    sense_move("e2e4", 1);
    main_loop();
    move_to_store_flag = true;
    main_loop();
    assert(lichess_pending_move == "e2e4" && lichess_played_moves.empty());
    assert(game.preview && written_pgn_moves == 0);
    assert(chess_validator::to_fen_string(&game.committed) == start_fen);

    move_to_store_flag = true;
    store_move.execute();
    assert(written_pgn_moves == 0);

    lichess_pending_move.clear();
    lichess_server_moves = {"d2d4"};
    move_to_store_flag = true;
    store_move.execute();
    assert(chess_validator::to_fen_string(&game.committed) == start_fen && written_pgn_moves == 0);

    lichess_server_moves = {"e2e4"};
    move_to_store_flag = true;
    store_move.execute();
    assert(lichess_played_moves == lichess_server_moves);
    assert(!game.preview && written_pgn_moves == 1);
    assert(chess_validator::to_fen_string(&game.committed) == e4_fen);
    assert(clock_white_ms == 909000 && clock_black_ms == 910000);
}
"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "store_move.cpp"
            path.write_text(test.replace("STORE_ACTION", action("store_move")).replace(
                "LOOP_ACTION", action("main_loop")))
            executable = path.with_suffix("")
            compiler = shlex.split(os.environ.get("CXX", "g++"))
            subprocess.run(
                compiler + ["-std=c++17", "-I", str(ROOT), str(path), "-o", str(executable)],
                check=True,
            )
            subprocess.run([executable], check=True)


if __name__ == "__main__":
    unittest.main()
