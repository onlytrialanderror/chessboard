#ifndef CHESSBOARD_LOGIC_H
#define CHESSBOARD_LOGIC_H

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <string>
#include <string_view>
#include <vector>

#include "chess_validator.h"

namespace chessboard_logic {

inline void debit_clock(uint32_t now, uint32_t &last_update, uint32_t &remaining) {
    const uint32_t elapsed = now - last_update;
    last_update = now;
    remaining = elapsed < remaining ? remaining - elapsed : 0;
}

inline std::string format_clock(uint32_t remaining) {
    const unsigned seconds = remaining / 1000 + (remaining % 1000 != 0);
    char buffer[16];
    std::snprintf(buffer, sizeof(buffer), "%02u:%02u", seconds / 60, seconds % 60);
    return buffer;
}

inline bool matches_castling(const std::array<int, 64> &differences,
                             int king_from, int king_to, int rook_from, int rook_to) {
    std::array<int, 64> expected{};
    expected[king_from] = expected[rook_from] = -1;
    expected[king_to] = expected[rook_to] = 1;
    return differences == expected;
}

inline bool is_uci_move(std::string_view move) {
    if (move.size() != 4 && move.size() != 5) return false;
    const auto square = [](char file, char rank) {
        return file >= 'a' && file <= 'h' && rank >= '1' && rank <= '8';
    };
    return square(move[0], move[1]) && square(move[2], move[3]) &&
           (move.size() == 4 || std::string_view("qrbn").find(move[4]) != std::string_view::npos);
}

inline bool parse_move_history(std::string_view text, std::vector<std::string> &moves) {
    std::vector<std::string> parsed;
    while (!text.empty()) {
        const auto end = text.find(' ');
        const auto move = text.substr(0, end);
        if (!is_uci_move(move)) return false;
        parsed.emplace_back(move);
        if (end == text.npos) break;
        text.remove_prefix(end + 1);
    }
    moves.swap(parsed);
    return true;
}

inline bool is_move_history_prefix(const std::vector<std::string> &played,
                                   const std::vector<std::string> &confirmed) {
    return played.size() <= confirmed.size() &&
           std::equal(played.begin(), played.end(), confirmed.begin());
}

inline const char *lichess_result(std::string_view winner, std::string_view status) {
    if (winner == "w" || winner == "1-0") return "1-0";
    if (winner == "b" || winner == "0-1") return "0-1";
    if (status == "draw" || status == "stalemate" || status == "timeout" || status == "outoftime")
        return "1/2-1/2";
    return "*";
}

inline const char *lichess_time_result(std::string_view result, std::string_view status) {
    if (status != "timeout" && status != "outoftime") return "";
    return result == "1/2-1/2" ? "Time expired" : "Won by time";
}

inline std::string repetition_key(const std::string &fen) {
    const auto counters = fen.rfind(' ', fen.rfind(' ') - 1);
    const auto en_passant = fen.rfind(' ', counters - 1);
    chess_validator::TableState position;
    if (!chess_validator::get_table_state(fen.c_str(), &position)) return {};
    if (position.en_passant_index >= 0) {
        const int to = position.en_passant_index;
        const int from_rank = to / 8 + (position.next_color_to_play == chess_validator::COLOR_WHITE ? 1 : -1);
        for (const int file : {to % 8 - 1, to % 8 + 1}) {
            if (file < 0 || file > 7 || from_rank < 0 || from_rank > 7) continue;
            const int from = from_rank * 8 + file;
            if (position.map[from] == (chess_validator::TYPE_PAWN | position.next_color_to_play) &&
                chess_validator::is_move_invalid(&position, from, to) == chess_validator::VALID) {
                return fen.substr(0, counters);
            }
        }
    }
    return fen.substr(0, en_passant + 1) + "-";
}

}  // namespace chessboard_logic

#endif
