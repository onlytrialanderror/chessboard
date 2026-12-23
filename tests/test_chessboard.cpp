#include <cassert>
#include <limits>

#include "chessboard_logic.h"

using chess_validator::DRAW_REASON;
using chess_validator::TableState;
using chess_validator::get_draw_reason;
using chess_validator::get_table_state;
using chess_validator::is_move_invalid;
using chess_validator::VALID;

// Build positions and simulated Hall readings independently of the ESPHome hardware layer.
TableState position_from_fen(const char *fen) {
    TableState position;
    assert(get_table_state(fen, &position));
    return position;
}

std::array<int, 64> sensed_board(const TableState &position) {
    std::array<int, 64> occupancy{};
    for (int square = 0; square < 64; ++square) {
        occupancy[square] = chessboard_logic::occupied_color(position.map[square]);
    }
    return occupancy;
}

std::optional<chessboard_logic::BoardMove> preview_move(
    const TableState &position, const std::array<int, 64> &occupancy,
    std::string_view expected = {}, bool validate = true) {
    chess_validator::INVALID_REASON reason;
    return chessboard_logic::prepare_board_move(position, occupancy,
        chessboard_logic::compare_board(position, occupancy), 'q', expected, validate, reason);
}

void test_moves() {
    const char *initial = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
    assert(is_move_invalid(initial, "e2e4") == VALID);
    assert(is_move_invalid(initial, "e2e5") != VALID);
    assert(is_move_invalid("3rk3/8/4K3/8/8/8/8/8 w - - 0 1", "e6e7") != VALID);
    assert(is_move_invalid("4k3/8/8/8/8/8/P6n/4K3 w - - 0 1", "a2h2") != VALID);
    assert(is_move_invalid("4k3/8/8/8/8/3n4/4P3/4K3 w - - 0 1", "e2d3") == VALID);
    assert(is_move_invalid("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 2", "e5d6") == VALID);
    assert(is_move_invalid("4k3/8/8/4P3/8/8/8/4K3 w - d6 0 2", "e5d6") != VALID);
}

void test_board_move_preview() {
    const auto &initial = chessboard_logic::starting_position();
    assert(!chessboard_logic::has_played_moves(initial));
    auto sensors = sensed_board(initial);
    sensors[52] = 0;
    sensors[36] = 1;
    assert(!preview_move(initial, sensors, "d2d4"));
    const auto e4 = preview_move(initial, sensors);
    assert(e4 && e4->uci == "e2e4" && e4->pgn == "e4");
    assert(chessboard_logic::white_to_move(initial) && !chessboard_logic::has_played_moves(initial));
    assert(!chessboard_logic::white_to_move(e4->position));
    assert(chessboard_logic::matches_board(e4->position, sensors));
    assert(std::string(chess_validator::to_fen_string(&e4->position)) ==
           "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 1");
    assert(chessboard_logic::repetition_key(e4->position).back() == '-');

    sensors[6] = 0;
    sensors[21] = -1;
    const auto nf6 = preview_move(e4->position, sensors, "g8f6");
    assert(nf6 && chessboard_logic::white_to_move(nf6->position));
    assert(nf6->pgn == "Nf6");
    assert(nf6->position.move_counter == 2 && nf6->position.half_move_clock == 1);
    assert(nf6->position.en_passant_index == -1);
}

void test_special_moves_from_sensors() {
    const auto castling = position_from_fen("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 7 11");
    auto sensors = sensed_board(castling);
    sensors[60] = 0;
    sensors[62] = 1;
    assert(!preview_move(castling, sensors));
    sensors[63] = 0;
    sensors[55] = 1;
    assert(!preview_move(castling, sensors));
    sensors[55] = 0;
    sensors[61] = 1;
    const auto castle = preview_move(castling, sensors);
    assert(castle && castle->pgn == "O-O");
    assert(chessboard_logic::move_san(castling, "e1g1") == "O-O");
    assert(std::string(chess_validator::to_fen_string(&castle->position)) ==
           "r3k2r/8/8/8/8/8/8/R4RK1 b kq - 8 11");

    sensors[4] = sensors[0] = 0;
    sensors[2] = sensors[3] = -1;
    const auto long_castle = preview_move(castle->position, sensors, "e8c8");
    assert(long_castle && long_castle->pgn == "O-O-O");
    assert(std::string(chess_validator::to_fen_string(&long_castle->position)) ==
           "2kr3r/8/8/8/8/8/8/R4RK1 w - - 9 12");

    const auto before_capture = position_from_fen("r3k2r/8/8/8/8/8/8/R3K2R b KQkq - 7 11");
    sensors = sensed_board(before_capture);
    sensors[0] = 0;
    sensors[56] = -1;
    const auto capture = preview_move(before_capture, sensors);
    assert(capture && std::string(chess_validator::to_fen_string(&capture->position)) ==
           "4k2r/8/8/8/8/8/8/r3K2R w Kk - 0 12");

    const auto ep = position_from_fen("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 2");
    sensors = sensed_board(ep);
    sensors[28] = 0;
    sensors[19] = 1;
    assert(!preview_move(ep, sensors));
    sensors[27] = 0;
    const auto ep_capture = preview_move(ep, sensors);
    assert(ep_capture && ep_capture->uci == "e5d6");
    assert(ep_capture->pgn == "exd6");
    assert(chessboard_logic::move_san(ep, "e5d6") == "exd6");
    assert(std::string(chess_validator::to_fen_string(&ep_capture->position)) ==
           "4k3/8/3P4/8/8/8/8/4K3 b - - 0 2");

    const auto promotion = position_from_fen("4k3/P7/8/8/8/8/8/4K3 w - - 0 8");
    sensors = sensed_board(promotion);
    sensors[8] = 0;
    sensors[0] = 1;
    const auto queen = preview_move(promotion, sensors);
    const auto knight = preview_move(promotion, sensors, "a7a8n");
    assert(queen && queen->uci == "a7a8q" && queen->pgn == "a8=Q+");
    assert(knight && knight->uci == "a7a8n" && knight->pgn == "a8=N");
    assert(chessboard_logic::move_san(promotion, "a7a8q") == "a8=Q+");
    assert(chessboard_logic::move_san(promotion, "a7a8n") == "a8=N");
    assert(std::string(chess_validator::to_fen_string(&knight->position)) ==
           "N3k3/8/8/8/8/8/8/4K3 b - - 0 8");
    assert(std::string(knight->result) == "1/2-1/2");

    const auto before_mate = position_from_fen("7k/5Q2/6K1/8/8/8/8/8 w - - 0 1");
    sensors = sensed_board(before_mate);
    sensors[13] = 0;
    sensors[14] = 1;
    const auto mate = preview_move(before_mate, sensors);
    assert(mate && mate->pgn == "Qg7#" && std::string(mate->result) == "1-0");
    assert(chessboard_logic::move_san(before_mate, "f7g7") == "Qg7#");
}

void test_unchecked_board_move() {
    const auto position = position_from_fen("4k3/8/8/8/3K4/8/8/R6R w - - 3 2");
    auto sensors = sensed_board(position);
    sensors[35] = 0;
    sensors[37] = 1;
    // The disabled validator still waits at the same two-square distance
    // for a potential castling operation, as the firmware did previously.
    assert(!preview_move(position, sensors, {}, false));

    sensors = sensed_board(position);
    sensors[56] = 0;
    sensors[49] = 1;
    assert(!preview_move(position, sensors));
    const auto unchecked = preview_move(position, sensors, {}, false);
    assert(unchecked && unchecked->uci == "a1b2" && unchecked->result[0] == '\0');
    assert(std::string(chess_validator::to_fen_string(&unchecked->position)) ==
           "4k3/8/8/8/3K4/8/1R6/7R b - - 4 2");
}

void test_castling_observation_and_king_safety() {
    // The king must be safe on e1, f1 and g1, and White must retain the right.
    assert(is_move_invalid("k3r3/8/8/8/8/8/8/4K2R w K - 0 1", "e1g1") != VALID);
    assert(is_move_invalid("k4r2/8/8/8/8/8/8/4K2R w K - 0 1", "e1g1") != VALID);
    assert(is_move_invalid("k5r1/8/8/8/8/8/8/4K2R w K - 0 1", "e1g1") != VALID);
    assert(is_move_invalid("k7/8/8/8/8/8/8/4K2R w - - 0 1", "e1g1") != VALID);

    // Mirror the same observation for Black on the queenside.
    const auto position = position_from_fen("r3k2r/8/8/8/8/8/8/R3K2R b KQkq - 0 1");
    auto sensors = sensed_board(position);
    chessboard_logic::CastlingObservation castling;
    const auto misplaced_rook = [&] {
        return castling.observe_misplaced_rook(position, sensors, chessboard_logic::compare_board(position, sensors));
    };
    sensors[4] = 0;
    sensors[2] = -1;
    assert(!misplaced_rook());
    sensors[0] = 0;
    sensors[4] = -1;
    assert(misplaced_rook());
    sensors[4] = 0;
    sensors[3] = -1;
    assert(!misplaced_rook());
    const auto move = preview_move(position, sensors);
    assert(move && move->uci == "e8c8" && move->pgn == "O-O-O");
}

void test_san_disambiguation() {
    const auto notation = [](const char *fen, const char *uci) {
        const auto position = position_from_fen(fen);
        const int from = chess_validator::get_index_from_notation(uci);
        const int to = chess_validator::get_index_from_notation(uci + 2);
        auto sensors = sensed_board(position);
        sensors[to] = sensors[from];
        sensors[from] = 0;
        const auto move = preview_move(position, sensors);
        assert(move);
        assert(chessboard_logic::move_san(position, uci) == move->pgn);
        return move->pgn;
    };
    assert(notation("4k3/8/8/8/8/8/4K3/R6R w - - 0 1", "a1d1") == "Rad1");
    assert(notation("4k3/8/8/8/8/R7/4K3/R7 w - - 0 1", "a1a2") == "R1a2");
    assert(notation("4k3/8/8/1N6/8/1N3N2/8/4K3 w - - 0 1", "b3d4") == "Nb3d4");
    // The e3 knight is pinned by the e8 rook, so the other knight needs no qualifier.
    assert(notation("k3r3/8/8/8/8/2N1N3/8/4K3 w - - 0 1", "c3d5") == "Nd5");
    assert(chessboard_logic::move_san(chessboard_logic::starting_position(), "e2e5").empty());
}

void test_fen_fields_and_move_notation() {
    auto position = chessboard_logic::starting_position();
    const std::string start = chess_validator::to_fen_string(&position);
    // This placement has 64 squares in total but distributes them across the wrong ranks.
    assert(!get_table_state("4k2/8/8/8/8/8/8/4K31 w - - 0 1", &position));
    assert(!get_table_state("4k3/8/8/8/8/8/8/4K3 w K-K - 0 1", &position));
    assert(!get_table_state("4k3/8/8/8/8/8/8/4K3 w - 0 1", &position));
    assert(chess_validator::to_fen_string(&position) == start);

    // Reusing a position drops castling rights omitted by the next FEN.
    assert(get_table_state("4k3/8/8/8/8/8/4P3/4K3 w - - 0 1", &position));
    assert(!position.white_king_castling && !position.white_queen_castling);
    assert(is_move_invalid(&position, "e2e4") == VALID);
    assert(is_move_invalid(&position, "e2e4q") == chess_validator::INVALID_UNIT_MOVE);
    assert(is_move_invalid(&position, "e2e") == chess_validator::INVALID_UNIT_MOVE);
    assert(chess_validator::apply_move(start.c_str(), "e2e5") == nullptr);
    assert(chess_validator::apply_move(start.c_str(), "e2e4") != nullptr);

    auto castling = position_from_fen("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1");
    chess_validator::fill_valid_moves(&castling);
    int castle_count = 0;
    for (auto *move = castling.first; move != nullptr; move = move->next) {
        if (move->source_index == 60 && (move->target_index == 58 || move->target_index == 62))
            ++castle_count;
    }
    assert(castle_count == 2);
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

void test_mating_material_by_color() {
    using namespace chess_validator;
    const auto insufficient = [](const char *fen, int color) {
        return has_insufficient_mating_material(position_from_fen(fen), color);
    };

    const char *queen_against_king = "4k3/8/8/8/8/8/Q7/4K3 w - - 0 1";
    assert(insufficient(queen_against_king, COLOR_BLACK));
    assert(!insufficient(queen_against_king, COLOR_WHITE));
    auto active_position = position_from_fen(queen_against_king);
    assert(get_draw_reason(&active_position) == DRAW_REASON::NO_DRAW);

    assert(insufficient("1n2k3/8/8/8/8/8/Q7/4K3 w - - 0 1", COLOR_BLACK));
    assert(!insufficient("1n2k3/8/8/8/8/8/R7/4K3 w - - 0 1", COLOR_BLACK));
    assert(insufficient("4k3/8/8/8/8/8/8/1B2K3 b - - 0 1", COLOR_WHITE));
    assert(!insufficient("4k3/p7/8/8/8/8/8/1B2K3 b - - 0 1", COLOR_WHITE));
    assert(!insufficient("4k3/8/8/8/8/8/8/NN2K3 b - - 0 1", COLOR_WHITE));
}

void test_repetition() {
    const auto repetition_key = [](const char *fen) {
        return chessboard_logic::repetition_key(position_from_fen(fen));
    };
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
    test_board_move_preview();
    test_special_moves_from_sensors();
    test_unchecked_board_move();
    test_castling_observation_and_king_safety();
    test_san_disambiguation();
    test_fen_fields_and_move_notation();
    test_fen_and_results();
    test_mating_material_by_color();
    test_repetition();
    test_clock_and_online_history();
}
