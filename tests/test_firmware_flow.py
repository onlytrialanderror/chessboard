import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path
from textwrap import dedent

ROOT = Path(__file__).resolve().parents[1]


class StoreMoveTests(unittest.TestCase):
    def test_move_confirmation_and_export(self):
        source = (ROOT / "chessboard.yaml").read_text()

        def action(script_id):
            # Compile the actual ESPHome lambdas so the test observes changes to their guards.
            script = source.split(f"  - id: {script_id}", 1)[1].split("\n  - id:", 1)[0]
            lines = []
            for line in script.split("      - lambda: |-\n", 1)[1].splitlines():
                if line.strip() and not line.startswith("          "):
                    break
                lines.append(line)
            return dedent("\n".join(lines))

        test = r"""
#include <cassert>
#include <cmath>
#include <ctime>

#include "chessboard_logic.h"

#define id(name) name
#define ESP_LOGW(...) ((void)0)
bool move_to_store_flag = false, game_running = true, game_finished = false, game_paused = false;
bool lichess_game_running = false, lichess_snapshot_ready = true, lichess_restore_before_retry = false;
bool lichess_is_my_color_white = true, lichess_game_otb = false, validator_enabled = true;
bool lichess_resync_required = false;
std::string current_move_uci_lichess, default_pawn_promotion_to = "Q", display_message_white, display_message_black;
int oled_white_acitve_page = 0, oled_black_acitve_page = 0;
char white_led = '?';
const int time_control_increment = 10;
uint32_t clock_white_ms = 899000, clock_black_ms = 900000, clock_updated_at = 0;
uint32_t clock_button_at = 0, fake_now = 0;
uint32_t millis() { return fake_now; }
void delay(uint32_t ms) { fake_now += ms; }

auto &game = chessboard_logic::game_position();
const std::string start_fen = chess_validator::to_fen_string(&game.committed);
const std::string e4_fen = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 1";
std::string lichess_pending_move, last_move_white, last_move_black, last_move_pgn;
std::vector<std::string> fen_position_history, lichess_played_moves, lichess_server_moves;
std::array<int, 64> raw_position_current{}, reset_scan_candidate{};
std::array<float, 64> physical_board{}, voltage_field_current{}, voltage_field_offset{},
    voltage_field_detection_threshold{};
std::array<int, 64> hall_sensor_order{};
uint32_t loop_durations_hall[1]{}, loop_durations_calc[1]{};
float voltage_field_drift = 0, loop_min_voltage_occupied[1]{}, loop_max_voltage_non_occupied[1]{};
int loop_max_deviation_field_idx[1]{};
bool debug_mode = false, hall_scan_valid = false;
int reset_scan_count = 0;
int median_array_index = 0;
int written_pgn_moves = 0, expected_fullmove = 1;
std::string outcome, outcome_reason;
std::string game_result, pgn_history = "1. e4", full_pgn;
const int time_control_duration = 900;
std::time_t game_started_at = 0, wall_time = 0;

// The fake local time zone is UTC+1. A game starting just before UTC midnight
// has a different date in the local and UTC PGN tags.
struct ESPTime {
    std::time_t timestamp;
    int utc_offset;
    static ESPTime from_epoch_local(std::time_t epoch) { return {epoch, 3600}; }
    static ESPTime from_epoch_utc(std::time_t epoch) { return {epoch, 0}; }
    bool is_valid() const { return timestamp > 0; }
    std::string strftime(const char *format) const {
        const auto adjusted = timestamp + utc_offset;
        char buffer[32];
        assert(std::strftime(buffer, sizeof(buffer), format, std::gmtime(&adjusted)));
        return buffer;
    }
};
struct {
    ESPTime utcnow() const { return ESPTime::from_epoch_utc(wall_time); }
} sntp_time;

// Model the shared mux select pins and four ADCs. The sensor lambdas must sample
// these inputs to observe a change. Changing the board leaves the old scan intact.
struct Pin {
    bool on = false;
    void turn_on() { on = true; }
    void turn_off() { on = false; }
} output_s1, output_s2, output_s3, output_s4;
struct Adc {
    int input;
    float state = 0;
    void update() {
        const int address = output_s1.on + 2 * output_s2.on + 4 * output_s3.on + 8 * output_s4.on;
        state = 2.5f + physical_board[4 * address + input];
    }
} current_hall_sensor_1{0}, current_hall_sensor_2{1},
  current_hall_sensor_3{2}, current_hall_sensor_4{3};

struct EmptyScript {
    void execute() {}
    void update() {}
} led_all_turn_off, fen_position_previous_string_sensor,
  timer_white, timer_black, oled_show_page_clock, update_chess_board, last_move_pgn_sensor,
  led_update_color_to_move, led_black_turn_off, led_white_turn_off, led_black_green, led_black_red,
  clear_display_messages, beep_short, redraw_displays;
struct WhiteLED {
    char color;
    void execute() { white_led = color; }
} led_white_green{'g'}, led_white_red{'r'};
struct {
    void execute(const std::string &result, const std::string &reason) {
        outcome = result;
        outcome_reason = reason;
        game_running = false;
        game_finished = true;
        move_to_store_flag = false;
        game.preview.reset();
    }
} inform_game_over;
struct {
    void execute(bool white, int fullmove) {
        assert(fullmove == expected_fullmove && white == (written_pgn_moves == 0));
        ++written_pgn_moves;
    }
} update_pgn_history;
struct { void execute() { lichess_pending_move = game.preview->uci; } } lichess_make_move;

struct {
    void execute() {
CLEAR_STAGED_ACTION
    }
} clear_staged_move;

struct {
    void execute(bool force) {
NEXT_MOVE_ACTION
    }
} lichess_show_next_move;

struct {
    void execute() {
VALIDATOR_ACTION
    }
} move_validator;

struct {
    void execute() {
LED_ACTION
    }
} led_update_valid_move;

struct {
    void execute() {
SCAN_ACTION
    }
} update_all_hall_sensors;

struct {
    void execute() {
OCCUPANCY_ACTION
    }
} update_raw_position_current;

struct {
    void execute() {
SETTLE_ACTION
    }
} settle_clock;

struct {
    void execute() {
RECORD_START_ACTION
    }
} record_game_start;

void export_pgn() {
PGN_ACTION
}

struct {
    void execute() {
STORE_ACTION
    }
} store_move;

void main_loop() {
LOOP_ACTION
}

void press_clock(bool white) {
    [&]() {
CLOCK_BUTTON_ACTION
    }();
    if (move_to_store_flag && !game.preview) main_loop();
}

void set_physical_board() {
    for (int square = 0; square < 64; ++square) {
        physical_board[square] = chessboard_logic::occupied_color(game.committed.map[square]);
    }
}

void sense_move(const char *move, int color) {
    set_physical_board();
    physical_board[chess_validator::get_index_from_notation(move)] = 0;
    physical_board[chess_validator::get_index_from_notation(move + 2)] = color;
}

void test_castling_transition() {
    const char *fen = "r2qkbnr/pbpn1ppp/1p1p4/1B2p3/4P3/1P3N2/PBPP1PPP/RN1QK2R w KQkq - 4 6";
    assert(chess_validator::get_table_state(fen, &game.committed));
    written_pgn_moves = 0;
    expected_fullmove = 6;

    // Sample the king on g1 while the rook is still on h1, then lift that rook.
    const int e1 = chess_validator::get_index_from_notation("e1");
    const int f1 = chess_validator::get_index_from_notation("f1");
    const int h1 = chess_validator::get_index_from_notation("h1");
    sense_move("e1g1", 1);
    main_loop();
    assert(!game.preview);
    physical_board[h1] = 0;
    main_loop();

    // The final pattern matches Rg1, but the earlier scan showed which piece moved.
    physical_board[e1] = 1;
    main_loop();
    assert(!game.preview && white_led == 'r');
    assert(display_message_white.find("Finish castling") != std::string::npos);
    press_clock(true);
    assert(!move_to_store_flag && written_pgn_moves == 0);
    assert(std::string(chess_validator::to_fen_string(&game.committed)) == fen);

    // Moving the misplaced rook to f1 completes the castle without a full reset.
    physical_board[e1] = 0;
    physical_board[f1] = 1;
    main_loop();
    assert(game.preview && game.preview->pgn == "O-O" && white_led == 'g');

    // Restoring the starting occupancy clears the observation, so Rg1 remains legal.
    set_physical_board();
    main_loop();
    sense_move("h1g1", 1);
    main_loop();
    assert(game.preview && game.preview->uci == "h1g1" && white_led == 'g');

    // The correct castle can also be detected without a separate king-only scan.
    set_physical_board();
    main_loop();
    sense_move("e1g1", 1);
    physical_board[h1] = 0;
    physical_board[f1] = 1;
    main_loop();
    assert(game.preview && game.preview->uci == "e1g1" && white_led == 'g');
    press_clock(true);
    main_loop();
    assert(!game.preview && last_move_pgn == "O-O" && written_pgn_moves == 1);
}

void test_time_forfeit() {
    const auto expire_clock = [](const char *fen, bool white) {
        assert(chess_validator::get_table_state(fen, &game.committed));
        outcome.clear();
        outcome_reason.clear();
        game_running = true;
        game_finished = false;
        move_to_store_flag = false;
        clock_white_ms = white ? 5 : 100;
        clock_black_ms = white ? 100 : 5;
        clock_updated_at = fake_now;
        fake_now += 5;
        settle_clock.execute();
    };

    expire_clock("4k3/8/8/8/8/8/Q7/4K3 w - - 0 1", true);
    assert(game_finished && outcome == "1/2-1/2");
    assert(outcome_reason == "Time expired with insufficient mating material");

    expire_clock("4k3/q7/8/8/8/8/8/1N2K3 b - - 0 1", false);
    assert(game_finished && outcome == "1/2-1/2");

    expire_clock("r3k3/8/8/8/8/8/P7/4K3 w - - 0 1", true);
    assert(game_finished && outcome == "0-1" && outcome_reason == "Won by time");
    expire_clock("4k3/p7/8/8/8/8/8/R3K3 b - - 0 1", false);
    assert(game_finished && outcome == "1-0" && outcome_reason == "Won by time");

    // The local clock may display zero online while the board waits for Lichess's result.
    lichess_game_running = true;
    lichess_server_moves = {"e2e4", "e7e5"};
    expire_clock("4k3/8/8/8/8/8/Q7/4K3 w - - 0 1", true);
    assert(clock_white_ms == 0 && game_running && !game_finished && outcome.empty());
}

void test_online_move_display() {
    assert(chess_validator::get_table_state("4k3/8/8/8/8/8/4K3/R6R w - - 0 1", &game.committed));
    game_running = true;
    game_finished = false;
    lichess_game_running = true;
    lichess_snapshot_ready = true;
    lichess_is_my_color_white = false;
    lichess_pending_move.clear();
    lichess_played_moves.clear();
    lichess_server_moves = {"a1d1", "e8f7"};
    current_move_uci_lichess.clear();
    expected_fullmove = 1;
    written_pgn_moves = 0;
    display_message_white.clear();

    lichess_show_next_move.execute(false);
    assert(current_move_uci_lichess == "a1d1");
    assert(display_message_black == R"({"n_lines": 1, "line_0": "Rad1"})");
    assert(oled_black_acitve_page == 2 && display_message_white.empty());
    assert(!game.preview && written_pgn_moves == 0);

    // The following SAN is calculated after the first server move is played on the board.
    sense_move("a1d1", 1);
    main_loop();
    assert(written_pgn_moves == 1 && last_move_pgn == "Rad1");
    assert(current_move_uci_lichess == "e8f7");
    assert(display_message_black == R"({"n_lines": 1, "line_0": "Kf7"})");
}

void test_early_press_and_adc_failure() {
    lichess_game_running = false;
    game_running = true;
    game_finished = false;
    game.committed = chessboard_logic::starting_position();
    game.preview.reset();
    move_to_store_flag = false;
    expected_fullmove = 1;
    written_pgn_moves = 0;
    clock_updated_at = 0;
    clock_white_ms = 5010;
    fake_now = 5009;
    sense_move("e2e4", 1);
    press_clock(true);
    main_loop();
    assert(last_move_pgn == "e4" && written_pgn_moves == 1 && !game_finished);

    const float drift = voltage_field_drift;
    set_physical_board();
    physical_board[24] = std::nanf("");
    main_loop();
    assert(!hall_scan_valid && !game_finished && voltage_field_drift == drift);
    set_physical_board();
    for (int square = 0; square < 64; square += 4) physical_board[square] = -2.5f;
    main_loop();
    assert(!hall_scan_valid && !game_finished);
    set_physical_board();
    main_loop();
    assert(hall_scan_valid && !game_finished);

    physical_board.fill(0.0f);
    main_loop();
    main_loop();
    assert(!game_finished);
    main_loop();
    assert(game_finished && outcome_reason == "Board reset");
}

int main() {
    voltage_field_offset.fill(2.5f);
    voltage_field_detection_threshold.fill(0.5f);
    for (int square = 0; square < 64; ++square) hall_sensor_order[square] = square;

    fake_now = 100;
    sense_move("d2d4", 1);
    main_loop();
    assert(game.preview && game.preview->uci == "d2d4" && written_pgn_moves == 0);

    // If the physical board changes after a button press, it needs a new confirmation.
    fake_now = 200;
    press_clock(true);
    assert(move_to_store_flag);
    sense_move("e2e4", 1);
    fake_now = 250;
    main_loop();
    assert(game.preview && game.preview->uci == "e2e4" && written_pgn_moves == 0);
    assert(chess_validator::to_fen_string(&game.committed) == start_fen);
    assert(!move_to_store_flag);
    settle_clock.execute();
    assert(clock_white_ms == 899000 - fake_now);

    fake_now = 1000;
    press_clock(true);
    fake_now = 1200;
    settle_clock.execute();
    assert(clock_white_ms == 898000 && clock_updated_at == 1000);
    main_loop();
    assert(clock_white_ms == 908000 && clock_black_ms == 900000 && clock_updated_at == 1000);
    assert(!game.preview && last_move_pgn == "e4" && written_pgn_moves == 1);
    assert(chess_validator::to_fen_string(&game.committed) == e4_fen);

    fake_now = 1500;
    sense_move("g8f6", -1);
    main_loop();
    fake_now = 1800;
    press_clock(false);
    fake_now = 2000;
    main_loop();
    assert(clock_white_ms == 908000 && clock_black_ms == 909200 && clock_updated_at == 1800);
    assert(game.committed.move_counter == 2 && game.committed.half_move_clock == 1);
    assert(chessboard_logic::white_to_move(game.committed) && written_pgn_moves == 2);

    lichess_game_running = true;
    game.committed = chessboard_logic::starting_position();
    written_pgn_moves = 0;
    sense_move("e2e4", 1);
    main_loop();
    press_clock(true);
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
    assert(clock_white_ms == 908000 && clock_black_ms == 909200);

    // A timely press must stand even if the validation scan ends after the deadline.
    lichess_game_running = false;
    game.committed = chessboard_logic::starting_position();
    written_pgn_moves = 0;
    fake_now = 3000;
    sense_move("e2e4", 1);
    main_loop();
    clock_white_ms = 10;
    clock_updated_at = 3100;
    fake_now = 3109;
    press_clock(true);
    main_loop();
    assert(fake_now > 3110 && outcome.empty());
    assert(clock_white_ms == 10001 && written_pgn_moves == 1);

    wall_time = 1704151800;  // 2024-01-01 at 23:30 UTC.
    record_game_start.execute();
    wall_time += 6 * 3600;
    export_pgn();
    assert(full_pgn.find("[Date \"2024.01.02\"]") != std::string::npos);
    assert(full_pgn.find("[UTCDate \"2024.01.01\"]") != std::string::npos);
    assert(full_pgn.find("[UTCTime \"23:30:00\"]") != std::string::npos);
    assert(full_pgn.find("[Result \"*\"]") < full_pgn.find("[UTCDate"));
    assert(full_pgn.find("[TimeControl \"900+10\"]\n\n1. e4 *") != std::string::npos);

    wall_time = 0;
    record_game_start.execute();
    export_pgn();
    assert(full_pgn.find("[Date \"????.??.??\"]") != std::string::npos);
    assert(full_pgn.find("[UTCDate") == std::string::npos);

    test_castling_transition();
    test_time_forfeit();
    test_online_move_display();
    test_early_press_and_adc_failure();
    assert(chessboard_logic::online_pgn({"f2f3", "e7e5", "g2g4", "d8h4"}) ==
           "1. f3 e5 2. g4 Qh4#");
    chess_validator::TableState dead;
    assert(chess_validator::get_table_state("8/8/8/8/8/2k5/8/Kq6 w - - 0 1", &dead));
    assert(chess_validator::cannot_mate_in_forced_line(dead, chess_validator::COLOR_BLACK));
}
"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "store_move.cpp"
            lambdas = {
                "SCAN_ACTION": action("update_all_hall_sensors").replace("$delay_before_adc_reading", "2"),
                "OCCUPANCY_ACTION": action("update_raw_position_current"),
                "SETTLE_ACTION": action("settle_clock"),
                "STORE_ACTION": action("store_move"),
                "LOOP_ACTION": action("main_loop"),
                "CLOCK_BUTTON_ACTION": action("clock_button_pressed"),
                "CLEAR_STAGED_ACTION": action("clear_staged_move"),
                "NEXT_MOVE_ACTION": action("lichess_show_next_move"),
                "VALIDATOR_ACTION": action("move_validator"),
                "LED_ACTION": action("led_update_valid_move"),
                "RECORD_START_ACTION": action("record_game_start"),
                "PGN_ACTION": action("create_full_pgn"),
            }
            for name, body in lambdas.items():
                test = test.replace(name, body)
            path.write_text(test)
            executable = path.with_suffix("")
            compiler = shlex.split(os.environ.get("CXX", "g++"))
            subprocess.run(
                compiler + ["-std=c++17", "-funsigned-char", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT), str(path), "-o", str(executable)],
                check=True,
            )
            subprocess.run([executable], check=True)


if __name__ == "__main__":
    unittest.main()
