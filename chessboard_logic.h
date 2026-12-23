#ifndef CHESSBOARD_LOGIC_H
#define CHESSBOARD_LOGIC_H

#include <algorithm>
#include <array>
#include <cctype>
#include <cstdint>
#include <cstdio>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

#include "chess_validator.h"

namespace chessboard_logic {

using chess_validator::is_uci_move;

// Debit the clock in milliseconds. The caller supplies the accounting time,
// which can be the instant of a confirmed button press.
inline void debit_clock(uint32_t now, uint32_t &last_update, uint32_t &remaining) {
    // Unsigned subtraction keeps elapsed time valid across a millis() wrap.
    const uint32_t elapsed = now - last_update;
    last_update = now;
    remaining = elapsed < remaining ? remaining - elapsed : 0;
}

inline std::string format_clock(uint32_t remaining) {
    // Show 00:01 for the final partial second. The clock reaches 00:00 at zero.
    const unsigned seconds = remaining / 1000 + (remaining % 1000 != 0);
    char buffer[16];
    std::snprintf(buffer, sizeof(buffer), "%02u:%02u", seconds / 60, seconds % 60);
    return buffer;
}

inline const chess_validator::TableState &starting_position() {
    // Parse the starting FEN once and reuse it for board checks and game resets.
    static const auto position = [] {
        chess_validator::TableState initial;
        chess_validator::get_table_state("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
                                         &initial);
        return initial;
    }();
    return position;
}

inline bool white_to_move(const chess_validator::TableState &position) {
    return position.next_color_to_play == chess_validator::COLOR_WHITE;
}

inline bool has_played_moves(const chess_validator::TableState &position) {
    // White's first move changes the turn. The fullmove number advances after Black's reply.
    return position.move_counter > 1 || !white_to_move(position);
}

// Match the Hall sensor values of +1 for White, -1 for Black, and 0 for an empty square.
// Piece identities remain in the position model throughout the game.
inline int occupied_color(int square) {
    if (square & chess_validator::COLOR_WHITE) return 1;
    if (square & chess_validator::COLOR_BLACK) return -1;
    return 0;
}

// Both arrays use a8 as index 0 and h1 as index 63. A match confirms occupancy
// and color on every square. The move history supplies the piece identities.
inline bool matches_board(const chess_validator::TableState &position,
                          const std::array<int, 64> &observed) {
    for (int square = 0; square < 64; ++square) {
        if (occupied_color(position.map[square]) != observed[square]) return false;
    }
    return true;
}

struct BoardChanges {
    // from and to retain the last changed squares for the moving side. They identify
    // a single piece only when there is one departure and one arrival.
    int from = -1;
    int to = -1;
    int king_from = -1;
    // Departures and arrivals count the moving side. changed_squares includes both colors.
    int departures = 0;
    int arrivals = 0;
    int changed_squares = 0;
    // Net change in total occupancy. Adding pieces gives a negative value.
    int pieces_removed = 0;

    bool looks_like_reset() const {
        // Large disturbances during local play are treated as clearing or resetting the board.
        return pieces_removed < -2 || pieces_removed > 4 || changed_squares > 6;
    }
};

// Reduce a scan to candidate origins and destinations. A captured piece can
// change the total occupancy even when its square stays occupied.
inline BoardChanges compare_board(const chess_validator::TableState &position,
                                  const std::array<int, 64> &observed) {
    BoardChanges changes;
    const int mover = white_to_move(position) ? 1 : -1;
    for (int square = 0; square < 64; ++square) {
        const int before = occupied_color(position.map[square]);
        const int after = observed[square];
        if (before == after) continue;

        ++changes.changed_squares;
        changes.pieces_removed += (before != 0) - (after != 0);
        // A capture counts as an arrival on a square previously occupied by the opponent.
        if (before == mover) {
            changes.from = square;
            ++changes.departures;
            if (position.map[square] & chess_validator::TYPE_KING) changes.king_from = square;
        }
        if (after == mover) {
            changes.to = square;
            ++changes.arrivals;
        }
    }
    return changes;
}

// A scan of the isolated king move disambiguates a later scan that looks like a
// rook move. This evidence is available only if the intermediate step was sampled.
struct CastlingObservation {
    int king_destination = -1;
    int rook_origin = -1;

    bool observe_misplaced_rook(const chess_validator::TableState &position,
                                const std::array<int, 64> &observed, const BoardChanges &changes) {
        const int mover = white_to_move(position) ? 1 : -1;
        if (king_destination >= 0 && observed[king_destination] != mover) {
            // The king is no longer observed on its destination. Drop the old inference.
            *this = {};
        }
        if (changes.changed_squares != 2 || changes.departures != 1 || changes.arrivals != 1) return false;

        // An isolated two-file king step shows which piece reached the destination.
        // Keep that observation while the rook is in hand or placed on the wrong square.
        if (changes.king_from >= 0) {
            const int rook = chess_validator::castling_rook_index(position, changes.king_from, changes.to);
            if (rook >= 0) {
                king_destination = changes.to;
                rook_origin = rook;
            }
        }

        // A rook placed on the king's old square can otherwise look like a rook
        // move onto the king's destination because the sensors only report color.
        return changes.from == rook_origin && changes.to == king_destination;
    }
};

struct BoardMove {
    // Position after the move. UCI identifies it for replay and pgn stores the display text.
    chess_validator::TableState position;
    std::string uci;
    std::string pgn;
    const char *result = "";
};

struct GamePosition {
    // store_move promotes the preview to the confirmed position after local or server confirmation.
    chess_validator::TableState committed = starting_position();
    std::optional<BoardMove> preview;
    // Observations span successive scans of the current turn. A commit or reset clears them.
    CastlingObservation castling;
};

inline GamePosition &game_position() {
    // ESPHome emits its globals before custom includes, so keep these types here.
    static GamePosition game;
    return game;
}

// Format the move body from the pre-move position. The caller adds check or mate
// after inspecting the resulting position. captured names the off-square pawn in en passant.
inline std::string move_pgn(const chess_validator::TableState &before, const std::string &uci,
                            int from, int to, int rook, int captured, bool check_rules) {
    using namespace chess_validator;
    if (rook >= 0) return to > from ? "O-O" : "O-O-O";

    const int piece = before.map[from];
    const char symbol = std::toupper(piece_symbol(piece));
    const bool pawn = piece & TYPE_PAWN;
    const bool capture = before.map[to] || captured >= 0;
    std::string pgn;
    if (!pawn) pgn += symbol;

    if (!check_rules) {
        // Free play can produce moves with no legal SAN. Keep its original coordinate notation.
        const bool single_queen = (piece & TYPE_QUEEN) &&
            std::count(std::begin(before.map), std::end(before.map), piece) == 1;
        if ((pawn && capture) || (!pawn && !(piece & (TYPE_KING | TYPE_BISHOP)) && !single_queen))
            pgn.append(uci, 0, 2);
    } else if (pawn) {
        if (capture) pgn += uci[0];
    } else if (!(piece & TYPE_KING)) {
        // SAN uses the shortest origin that distinguishes this move from other legal
        // moves by the same piece type. An alternative pinned piece does not count.
        bool ambiguous = false;
        bool same_file = false;
        bool same_rank = false;
        for (int other = 0; other < 64; ++other) {
            if (other == from || before.map[other] != piece ||
                is_move_invalid(&before, other, to) != VALID) continue;
            ambiguous = true;
            same_file |= other % 8 == from % 8;
            same_rank |= other / 8 == from / 8;
        }
        // Prefer the file, then the rank if the file is shared. Use both if each is shared.
        if (ambiguous && (!same_file || same_rank)) pgn += uci[0];
        if (same_file) pgn += uci[1];
    }
    if (capture) pgn += 'x';
    pgn.append(uci, 2, 2);
    if (uci.size() == 5) {
        pgn += '=';
        pgn += static_cast<char>(std::toupper(uci[4]));
    }
    return pgn;
}

// The side to move in after is the defender. Only a position in check needs the
// mate test, which generates the defender's legal replies.
inline char move_check_suffix(chess_validator::TableState &after) {
    using namespace chess_validator;
    if (!is_king_in_check(&after, after.next_color_to_play)) return '\0';
    return is_check_mate(&after) ? '#' : '+';
}

// Format the next server move from the position before it is played on the board.
// An empty result lets the display fall back to the original UCI coordinates.
inline std::string move_san(const chess_validator::TableState &before, const std::string &uci) {
    using namespace chess_validator;
    if (is_move_invalid(&before, uci.c_str()) != VALID) return {};

    const int from = get_index_from_notation(uci.c_str());
    const int to = get_index_from_notation(uci.c_str() + 2);
    auto san = move_pgn(before, uci, from, to, castling_rook_index(before, from, to),
                        en_passant_capture_index(before, from, to), true);
    auto after = apply_move(&before, uci.c_str());
    if (const char suffix = move_check_suffix(after)) san += suffix;
    return san;
}

// Build a preview against the last committed position. An incomplete scan leaves
// reason as VALID. Once all squares match the projected move, a rule failure can
// supply a specific error for the OLED.
inline std::optional<BoardMove> prepare_board_move(
    const chess_validator::TableState &before, const std::array<int, 64> &observed,
    const BoardChanges &changes, char promotion_piece, std::string_view expected_uci,
    bool validate_rules, chess_validator::INVALID_REASON &reason) {
    using namespace chess_validator;
    reason = VALID;
    int from = changes.from;
    int to = changes.to;
    if (changes.departures == 2 && changes.arrivals == 2 && changes.king_from >= 0) {
        // For castling, the two moved pieces must match one of the king's castling destinations.
        // The full occupancy check below also verifies the rook's move.
        from = changes.king_from;
        const int mover = occupied_color(before.map[from]);
        to = -1;
        for (const int destination : {from - 2, from + 2}) {
            if (destination >= 0 && destination < 64 && observed[destination] == mover &&
                castling_rook_index(before, from, destination) >= 0) {
                to = destination;
                break;
            }
        }
        if (to < 0) return std::nullopt;
    } else if (changes.departures != 1 || changes.arrivals != 1) {
        // Ordinary moves and captures have one departure and arrival for the mover.
        return std::nullopt;
    }

    const int piece = before.map[from];
    const bool pawn = piece & TYPE_PAWN;
    const int rook = castling_rook_index(before, from, to);
    const int captured = en_passant_capture_index(before, from, to);
    if (!validate_rules && expected_uci.empty() && !before.map[to]) {
        // Even with rule checking disabled, wait for the other piece on special moves.
        const int distance = abs(to - from);
        if ((pawn && (distance == 7 || distance == 9) && captured < 0) ||
            ((piece & TYPE_KING) && distance == 2 && rook < 0)) return std::nullopt;
    }

    std::string uci(4, ' ');
    get_notation_from_index(from, uci.data());
    get_notation_from_index(to, uci.data() + 2);
    if (pawn && to / 8 == (white_to_move(before) ? 0 : 7)) {
        // Sensors cannot distinguish promotion pieces. A server replay supplies its own choice.
        uci += expected_uci.size() == 5 ? expected_uci[4] : promotion_piece;
    }
    // Replay requires the exact coordinates from the server, including any promotion suffix.
    if (!expected_uci.empty() && uci != expected_uci) return std::nullopt;

    // Compare the entire projected board, including any moved rook or captured pawn.
    // This also rejects unrelated changes and leaves the confirmed position untouched.
    const auto after = apply_move(&before, uci.c_str());
    if (!matches_board(after, observed)) return std::nullopt;
    const bool check_rules = validate_rules || !expected_uci.empty();
    if (check_rules) {
        reason = is_move_invalid(&before, uci.c_str());
        if (reason != VALID) return std::nullopt;
    }

    BoardMove move{after, uci, move_pgn(before, uci, from, to, rook, captured, check_rules)};
    if (check_rules) {
        const char suffix = move_check_suffix(move.position);
        if (suffix) move.pgn += suffix;
        if (suffix == '#') {
            move.result = white_to_move(before) ? "1-0" : "0-1";
        } else if (get_draw_reason(&move.position) != NO_DRAW) {
            move.result = "1/2-1/2";
        }
    }
    return move;
}

inline bool parse_move_history(std::string_view text, std::vector<std::string> &moves) {
    // Replace the caller's history only after validating the whole snapshot.
    // An empty snapshot clears the move list at the start of a game.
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

// The physical board can lag behind, so a shorter matching history is valid.
// Firmware asks for a resync if any already played move differs from the server history.
inline bool is_move_history_prefix(const std::vector<std::string> &played,
                                   const std::vector<std::string> &confirmed) {
    return played.size() <= confirmed.size() &&
           std::equal(played.begin(), played.end(), confirmed.begin());
}

inline const char *lichess_result(std::string_view winner, std::string_view status) {
    // The board stream uses w/b and the account event uses the PGN result.
    if (winner == "w" || winner == "1-0") return "1-0";
    if (winner == "b" || winner == "0-1") return "0-1";
    if (status == "draw" || status == "stalemate" || status == "timeout" || status == "outoftime")
        return "1/2-1/2";
    return "*";
}

inline const char *lichess_time_result(std::string_view result, std::string_view status) {
    // Use the game result to distinguish a timeout draw from a win on time.
    if (status != "timeout" && status != "outoftime") return "";
    return result == "1/2-1/2" ? "Time expired" : "Won by time";
}

inline std::string repetition_key(const chess_validator::TableState &position) {
    // Repetition depends on placement, turn and legal move rights. Drop both FEN counters.
    const std::string fen = chess_validator::to_fen_string(&position);
    const auto counters = fen.rfind(' ', fen.rfind(' ') - 1);
    const auto en_passant = fen.rfind(' ', counters - 1);
    if (position.en_passant_index >= 0) {
        // Keep the en passant target only when a legal capture exists. A pinned
        // adjacent pawn, for example, does not make the positions distinct.
        const int to = position.en_passant_index;
        // White advances toward smaller array indices, so its pawn starts one rank below.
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

inline bool same_player(std::string_view left, std::string_view right) {
    return std::equal(left.begin(), left.end(), right.begin(), right.end(),
        [](unsigned char a, unsigned char b) { return std::tolower(a) == std::tolower(b); });
}

inline bool supported_online_position(const std::string &variant, const std::string &fen) {
    if (variant != "standard") return false;
    if (fen.empty() || fen == "startpos") return true;
    chess_validator::TableState initial;
    return chess_validator::get_table_state(fen.c_str(), &initial) &&
           repetition_key(initial) == repetition_key(starting_position());
}

// Replay the server history independently of the pieces already moved on the board.
inline std::optional<std::string> online_pgn(const std::vector<std::string> &moves) {
    auto position = starting_position();
    std::string pgn;
    for (const auto &uci : moves) {
        const auto san = move_san(position, uci);
        if (san.empty()) return std::nullopt;
        if (!pgn.empty()) pgn += ' ';
        if (white_to_move(position)) pgn += std::to_string(position.move_counter) + ". ";
        pgn += san;
        position = chess_validator::apply_move(&position, uci.c_str());
    }
    return pgn;
}

}  // namespace chessboard_logic

#endif
