#include <cassert>
#include <limits>

#include "chessboard_logic.h"

using chess_validator::DRAW_REASON;
using chess_validator::TableState;
using chess_validator::get_draw_reason;
using chess_validator::get_table_state;
using chess_validator::is_move_invalid;
using chess_validator::VALID;

void test_moves() {
    const char *initial = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
    assert(is_move_invalid(initial, "e2e4") == VALID);
    assert(is_move_invalid(initial, "e2e5") != VALID);
    assert(is_move_invalid("3rk3/8/4K3/8/8/8/8/8 w - - 0 1", "e6e7") != VALID);
    assert(is_move_invalid("4k3/8/8/8/8/8/P6n/4K3 w - - 0 1", "a2h2") != VALID);
    assert(is_move_invalid("4k3/8/8/8/8/3n4/4P3/4K3 w - - 0 1", "e2d3") == VALID);
    assert(is_move_invalid("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 2", "e5d6") == VALID);
    assert(is_move_invalid("4k3/8/8/4P3/8/8/8/4K3 w - d6 0 2", "e5d6") != VALID);

    std::array<int, 64> differences{};
    differences[60] = differences[63] = -1;
    differences[61] = differences[55] = 1;
    assert(!chessboard_logic::matches_castling(differences, 60, 62, 63, 61));
    differences[55] = 0;
    differences[62] = 1;
    assert(chessboard_logic::matches_castling(differences, 60, 62, 63, 61));
}

void test_fen_and_results() {
    TableState counters;
    const char *fen = "4k3/8/8/8/8/8/R7/4K3 w - - 123 105";
    assert(get_table_state(fen, &counters));
    assert(counters.half_move_clock == 123 && counters.move_counter == 105);
    assert(std::string(chess_validator::to_fen_string(&counters)) == fen);
    assert(!get_table_state("4k3/8/8/8/8/8/R7/4K3 w - - 12x 105", &counters));
    assert(!get_table_state("4k3/8/8/8/8/8/R7/4K3 w - - 12", &counters));

    const auto draw = [](const char *position) {
        TableState state;
        assert(get_table_state(position, &state));
        return get_draw_reason(&state);
    };
    assert(draw("4k3/8/8/8/8/8/R7/4K3 w - - 0 75") == DRAW_REASON::NO_DRAW);
    assert(draw("4k3/8/8/8/8/8/R7/4K3 w - - 149 80") == DRAW_REASON::NO_DRAW);
    assert(draw("4k3/8/8/8/8/8/R7/4K3 w - - 150 80") == DRAW_REASON::SEVENTYFIVE_MOVES);
    assert(draw("7k/6Q1/6K1/8/8/8/8/8 b - - 150 80") == DRAW_REASON::NO_DRAW);
    assert(draw("4k3/8/8/8/8/8/8/1BN1K3 w - - 0 1") == DRAW_REASON::NO_DRAW);
    assert(draw("4k3/8/8/8/8/8/8/1B2K3 w - - 0 1") == DRAW_REASON::INSUFFICIENT_MATERIAL);
    assert(draw("k7/2Q5/2K5/8/8/8/8/8 b - - 0 1") == DRAW_REASON::STALEMATE);
}

void test_repetition() {
    using chessboard_logic::repetition_key;
    assert(repetition_key("4k3/8/8/8/8/8/8/4K2R w K - 0 1") ==
           repetition_key("4k3/8/8/8/8/8/8/4K2R w K - 8 9"));
    assert(repetition_key("4k3/8/8/8/8/8/8/4K2R w K - 0 1") !=
           repetition_key("4k3/8/8/8/8/8/8/4K2R w - - 0 1"));
    assert(repetition_key("4k3/8/8/8/8/8/8/4K2R w K - 0 1") !=
           repetition_key("4k3/8/8/8/8/8/8/4K2R b K - 0 1"));
    assert(repetition_key("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 2") !=
           repetition_key("4k3/8/8/3pP3/8/8/8/4K3 w - - 0 2"));
    assert(repetition_key("k3r3/8/8/3pP3/8/8/8/4K3 w - d6 0 2") ==
           repetition_key("k3r3/8/8/3pP3/8/8/8/4K3 w - - 0 2"));
}

void test_clock_and_online_history() {
    uint32_t last_update = 0;
    uint32_t remaining = 5200;
    chessboard_logic::debit_clock(1550, last_update, remaining);
    assert(remaining == 3650);
    assert(chessboard_logic::format_clock(remaining) == "00:04");
    chessboard_logic::debit_clock(7000, last_update, remaining);
    assert(remaining == 0);
    last_update = std::numeric_limits<uint32_t>::max() - 4;
    remaining = 100;
    chessboard_logic::debit_clock(5, last_update, remaining);
    assert(remaining == 90);

    std::vector<std::string> moves;
    assert(chessboard_logic::parse_move_history("", moves) && moves.empty());
    assert(chessboard_logic::parse_move_history("e2e4 e7e5 a7a8n", moves));
    assert(moves.back() == "a7a8n");
    assert(chessboard_logic::is_move_history_prefix({"e2e4", "e7e5"}, moves));
    assert(!chessboard_logic::is_move_history_prefix(moves, {"e2e4"}));
    assert(!chessboard_logic::is_move_history_prefix({"d2d4"}, moves));
    assert(!chessboard_logic::parse_move_history("e2e4 illegal", moves));
    assert(moves.size() == 3);
    assert(std::string_view(chessboard_logic::lichess_result("w", "mate")) == "1-0");
    assert(std::string_view(chessboard_logic::lichess_result("", "aborted")) == "*");
    assert(std::string_view(chessboard_logic::lichess_result("", "outoftime")) == "1/2-1/2");
    assert(std::string_view(chessboard_logic::lichess_time_result("1/2-1/2", "outoftime")) == "Time expired");
}

int main() {
    test_moves();
    test_fen_and_results();
    test_repetition();
    test_clock_and_online_history();
}
