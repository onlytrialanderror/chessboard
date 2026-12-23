#ifndef CHESS_VALIDATOR_H
#define CHESS_VALIDATOR_H

#include <array>
#include <charconv>
#include <cstdio>
#include <cstdlib>
#include <limits>
#include <string_view>

/*
    Implemented by rilpires
    See: https://github.com/rilpires/chess_fen_validator/blob/master/chess_validator.h

    DEMO:
    int main(){
        while(1){
            string fen_string,move;

            cout << "State?" << endl;
            getline( cin , fen_string );
            cout << "Move?" << endl;
            getline( cin , move );
            
            chess_validator::TableState table_state;
            chess_validator::get_table_state( fen_string.c_str() , &table_state );
            chess_validator::INVALID_REASON invalid = chess_validator::is_move_invalid( &table_state , move.c_str() );
            if( invalid ){
                switch(invalid){
                    case chess_validator::INVALID_FEN_STRING:
                        cout << "Invalid move... reason: INVALID_FEN_STRING" << endl; break;
                    case chess_validator::NOT_PLAYER_TURN:
                        cout << "Invalid move... reason: NOT_PLAYER_TURN" << endl; break;
                    case chess_validator::NO_UNIT:
                        cout << "Invalid move... reason: NO_UNIT" << endl; break;
                    case chess_validator::SAME_PLACE:
                        cout << "Invalid move... reason: SAME_PLACE" << endl; break;
                    case chess_validator::CAPTURING_SAME_COLOR:
                        cout << "Invalid move... reason: CAPTURING_SAME_COLOR" << endl; break;
                    case chess_validator::INVALID_UNIT_MOVE:
                        cout << "Invalid move... reason: INVALID_UNIT_MOVE" << endl; break;
                    case chess_validator::KING_IN_CHECK:
                        cout << "Invalid move... reason: KING_IN_CHECK" << endl; break;
                }
            } else {
                chess_validator::TableState new_table_state = chess_validator::apply_move( &table_state , move.c_str() );
                cout << "Valid move! New state:\n" << chess_validator::to_fen_string(&new_table_state) << endl;
            }
        }
    }
*/

namespace chess_validator {

typedef long long int int64;

template<typename T>
T abs( T t ){ return( (t>0)?(t):(-t) ); }

enum SQUARE : unsigned char {
    NONE        = 0,
    
    COLOR_WHITE = (1<<0),
    COLOR_BLACK = (1<<1) ,
    
    TYPE_PAWN   = (1<<2) ,
    TYPE_ROOK   = (1<<3) ,
    TYPE_KNIGHT = (1<<4) ,
    TYPE_BISHOP = (1<<5) ,
    TYPE_KING   = (1<<6) ,
    TYPE_QUEEN  = (1<<7) ,

};

enum INVALID_REASON : int {
    VALID  = 0,
    INVALID_FEN_STRING ,
    NOT_PLAYER_TURN ,
    NO_UNIT ,
    SAME_PLACE ,
    CAPTURING_SAME_COLOR ,
    INVALID_UNIT_MOVE ,
    KING_IN_CHECK
};

enum DRAW_REASON : int {
    NO_DRAW = 0 ,
    STALEMATE ,
    INSUFFICIENT_MATERIAL ,
    SEVENTYFIVE_MOVES 
};

struct TableState {
    unsigned char map[64]{};
    char next_color_to_play = COLOR_WHITE;
    bool white_king_castling = false;
    bool white_queen_castling = false;
    bool black_king_castling = false;
    bool black_queen_castling = false;
    int en_passant_index = -1;
    int half_move_clock = 0;
    int move_counter = 0;

    struct AvailableMoveIterator {
        unsigned char source_index , target_index;
        AvailableMoveIterator* next = nullptr;
    };
    // The list is derived from this position. Copies carry the board and rule state only.
    AvailableMoveIterator *first = nullptr , *last = nullptr;
    
    void operator=( const TableState& other ){
        if (this == &other) return;
        clear_available_moves();
        for( int i = 0 ; i < 64 ; i++ )map[i] = other.map[i];
        next_color_to_play = other.next_color_to_play;
        white_king_castling = other.white_king_castling;
        white_queen_castling = other.white_queen_castling;
        black_king_castling = other.black_king_castling;
        black_queen_castling = other.black_queen_castling;
        en_passant_index = other.en_passant_index;
        half_move_clock = other.half_move_clock;
        move_counter = other.move_counter;
    }

    TableState() = default;
    TableState(const TableState &other) { *this = other; }
    ~TableState() { clear_available_moves(); }

    void clear_available_moves() {
        while (first) {
            auto *next = first->next;
            delete first;
            first = next;
        }
        last = nullptr;
    }
};

char buff[512];

// Coordinates use a8 as index 0 and advance by one file or eight squares per rank.
int get_index_from_notation(const char *square) {
    if (!square || square[0] < 'a' || square[0] > 'h' || square[1] < '1' || square[1] > '8')
        return -1;
    return (square[0] - 'a') + (('8' - square[1]) * 8);
}

bool is_uci_move(std::string_view move) {
    if (move.size() != 4 && move.size() != 5) return false;
    return get_index_from_notation(move.data()) >= 0 &&
           get_index_from_notation(move.data() + 2) >= 0 &&
           (move.size() == 4 || std::string_view("qrbn").find(move[4]) != std::string_view::npos);
}

bool get_table_state(const char *fen_string, TableState *position) {
    if (!fen_string || !position) return false;
    std::string_view fen(fen_string);
    std::array<std::string_view, 6> fields;
    // Slice complete fields first so malformed notation cannot spill into a neighboring field.
    for (auto &field : fields) {
        const auto first = fen.find_first_not_of(' ');
        if (first == fen.npos) return false;
        fen.remove_prefix(first);
        const auto end = fen.find(' ');
        field = fen.substr(0, end);
        fen.remove_prefix(field.size());
    }
    if (fen.find_first_not_of(' ') != fen.npos) return false;

    TableState parsed;
    int rank = 0;
    int file = 0;
    for (char symbol : fields[0]) {
        if (symbol == '/') {
            if (file != 8 || rank == 7) return false;
            ++rank;
            file = 0;
        } else if (symbol >= '1' && symbol <= '8') {
            file += symbol - '0';
            if (file > 8) return false;
        } else {
            if (file == 8) return false;
            const bool black = symbol >= 'a' && symbol <= 'z';
            switch (black ? symbol - 'a' + 'A' : symbol) {
                case 'P': parsed.map[rank * 8 + file] = TYPE_PAWN; break;
                case 'N': parsed.map[rank * 8 + file] = TYPE_KNIGHT; break;
                case 'B': parsed.map[rank * 8 + file] = TYPE_BISHOP; break;
                case 'R': parsed.map[rank * 8 + file] = TYPE_ROOK; break;
                case 'Q': parsed.map[rank * 8 + file] = TYPE_QUEEN; break;
                case 'K': parsed.map[rank * 8 + file] = TYPE_KING; break;
                default: return false;
            }
            parsed.map[rank * 8 + file] |= black ? COLOR_BLACK : COLOR_WHITE;
            ++file;
        }
    }
    if (rank != 7 || file != 8) return false;

    if (fields[1] == "w" || fields[1] == "W") parsed.next_color_to_play = COLOR_WHITE;
    else if (fields[1] == "b" || fields[1] == "B") parsed.next_color_to_play = COLOR_BLACK;
    else return false;

    if (fields[2] != "-") {
        for (char symbol : fields[2]) {
            bool *right = nullptr;
            switch (symbol) {
                case 'K': right = &parsed.white_king_castling; break;
                case 'Q': right = &parsed.white_queen_castling; break;
                case 'k': right = &parsed.black_king_castling; break;
                case 'q': right = &parsed.black_queen_castling; break;
                default: return false;
            }
            if (*right) return false;
            *right = true;
        }
    }

    if (fields[3] != "-") {
        if (fields[3].size() != 2 || (fields[3][1] != '3' && fields[3][1] != '6')) return false;
        parsed.en_passant_index = get_index_from_notation(fields[3].data());
        if (parsed.en_passant_index < 0) return false;
    }

    const auto parse_counter = [](std::string_view field, int &value, int minimum) {
        const char *end = field.data() + field.size();
        const auto result = std::from_chars(field.data(), end, value);
        return result.ec == std::errc{} && result.ptr == end && value >= minimum;
    };
    if (!parse_counter(fields[4], parsed.half_move_clock, 0) ||
        !parse_counter(fields[5], parsed.move_counter, 1)) return false;

    // Commit parsed fields together and discard any derived move list on the old position.
    *position = parsed;
    return true;
}

void            push_available_move( TableState* ptr_table_state , unsigned char source_index , unsigned char target_index ){
    TableState::AvailableMoveIterator* n = new TableState::AvailableMoveIterator();
    n->source_index = source_index;
    n->target_index = target_index;
    if( ptr_table_state->first == nullptr ){
        ptr_table_state->first = n;
        ptr_table_state->last = n;
    } else {
        ptr_table_state->last->next = n;
        ptr_table_state->last = n;
    }
};
void            get_notation_from_index( int index , char* str ){
    int x = index % 8;
    int y = index / 8;
    switch (x){
        case 0: str[0] = 'a'; break;
        case 1: str[0] = 'b'; break;
        case 2: str[0] = 'c'; break;
        case 3: str[0] = 'd'; break;
        case 4: str[0] = 'e'; break;
        case 5: str[0] = 'f'; break;
        case 6: str[0] = 'g'; break;
        case 7: str[0] = 'h'; break;
    }
    str[1] = (8-y) + 48;
}
// FEN uses uppercase for White and lowercase for Black. The board display uses 0 for empty.
char piece_symbol(int square) {
    char symbol;
    switch (square & ~(COLOR_WHITE | COLOR_BLACK)) {
        case TYPE_PAWN:   symbol = 'P'; break;
        case TYPE_KNIGHT: symbol = 'N'; break;
        case TYPE_BISHOP: symbol = 'B'; break;
        case TYPE_ROOK:   symbol = 'R'; break;
        case TYPE_QUEEN:  symbol = 'Q'; break;
        case TYPE_KING:   symbol = 'K'; break;
        default:          return '0';
    }
    return square & COLOR_BLACK ? symbol - 'A' + 'a' : symbol;
}

// The returned pointer refers to a shared buffer overwritten by the next serialization.
const char*     to_fen_string( const TableState* ptr_table_state ){
    int string_iterator = 0;
    for( int y = 0 ; y < 8 ; y++ )
    for( int white_space_count = 0 , x = 0 ; x < 8 ; x++ )
    {
        int index = x + 8*y;
        int square = ptr_table_state->map[index];
        if( square ){
            
            if( white_space_count ){
                buff[string_iterator++] = white_space_count + 48; // int to ascii character
                white_space_count = 0;
            }

            buff[string_iterator++] = piece_symbol(square);
        } else white_space_count++;

        if( x==7 && y!=7){
            if( white_space_count ) buff[string_iterator++] = white_space_count + 48; // int to ascii character
            buff[string_iterator++] = '/';
        } else if ( index == 63 && white_space_count ) {
            buff[string_iterator++] = white_space_count+48;
        }
    }

    buff[string_iterator++] = ' ';
    if( ptr_table_state->next_color_to_play == COLOR_WHITE ) buff[string_iterator++] = 'w';
    if( ptr_table_state->next_color_to_play == COLOR_BLACK ) buff[string_iterator++] = 'b';
    
    buff[string_iterator++] = ' ';
    if( !(ptr_table_state->black_king_castling 
        || ptr_table_state->black_queen_castling 
        || ptr_table_state->white_king_castling 
        || ptr_table_state->white_queen_castling))
        buff[string_iterator++] = '-';
    else{
        if( ptr_table_state->white_king_castling  ) buff[string_iterator++] = 'K';
        if( ptr_table_state->white_queen_castling ) buff[string_iterator++] = 'Q';
        if( ptr_table_state->black_king_castling  ) buff[string_iterator++] = 'k';
        if( ptr_table_state->black_queen_castling ) buff[string_iterator++] = 'q';
    }

    buff[string_iterator++] = ' ';
    if( ptr_table_state->en_passant_index >= 0 ){
        char en_passant_notation[2];
        get_notation_from_index(ptr_table_state->en_passant_index,en_passant_notation);
        buff[string_iterator++] = en_passant_notation[0];
        buff[string_iterator++] = en_passant_notation[1];
    }else{
        buff[string_iterator++]='-';
    }

    buff[string_iterator++] = ' ';
    
    char aux_buff[32];
    sprintf( aux_buff , "%d." , ptr_table_state->half_move_clock );
    for( int j = 0 ; aux_buff[j] !='.' ; j++ )
        buff[string_iterator++] = aux_buff[j];
    
    buff[string_iterator++] = ' ';

    sprintf( aux_buff , "%d." , ptr_table_state->move_counter );
    for( int j = 0 ; aux_buff[j] !='.' ; j++ )
        buff[string_iterator++] = aux_buff[j];
    

    buff[string_iterator++] = '\0';

    return buff;
}
// Find the rook for a king moving two files from its home square with a clear path.
// is_move_invalid checks castling rights and attacked squares separately.
int castling_rook_index(const TableState &position, int from, int to) {
    const int king = position.map[from];
    if (!(king & TYPE_KING)) return -1;
    const bool white = king & COLOR_WHITE;
    const int home = white ? 60 : 4;
    const int step = to > from ? 1 : -1;
    if (from != home || to != home + 2 * step) return -1;
    const int rook = home + (step > 0 ? 3 : -4);
    if (position.map[rook] != (TYPE_ROOK | (white ? COLOR_WHITE : COLOR_BLACK))) return -1;
    for (int square = home + step; square != rook; square += step) {
        if (position.map[square]) return -1;
    }
    return rook;
}

// Resolve the opposing pawn behind the empty target square recorded by the double step.
int en_passant_capture_index(const TableState &position, int from, int to) {
    const int piece = position.map[from];
    if (!(piece & TYPE_PAWN) || to != position.en_passant_index || position.map[to]) return -1;
    const bool white = piece & COLOR_WHITE;
    const int forward = white ? -1 : 1;
    if (to / 8 - from / 8 != forward || abs(to % 8 - from % 8) != 1) return -1;
    const int captured = to - 8 * forward;
    return position.map[captured] == (TYPE_PAWN | (white ? COLOR_BLACK : COLOR_WHITE)) ? captured : -1;
}

TableState      apply_move( const TableState* ptr_table_state , int source_index , int target_index , int promotion_unit ){
    // The caller must provide valid indexes and a piece on the source square.
    const TableState& old_state = *ptr_table_state;
    TableState ret = *ptr_table_state;
    int source_square = old_state.map[source_index];
    int target_square = old_state.map[target_index];
    
    // Ending castling ability
    if( source_square & COLOR_WHITE ){
        if( source_square & TYPE_KING ){
            ret.white_king_castling = false;
            ret.white_queen_castling = false;
        } 
        else if ( source_square & TYPE_ROOK ){
            if( source_index == 56 ) ret.white_queen_castling = false;
            if( source_index == 63 ) ret.white_king_castling = false;
        }
    } 
    else if( source_square & COLOR_BLACK ){
        if( source_square & TYPE_KING ){
            ret.black_king_castling = false;
            ret.black_queen_castling = false;
        } 
        else if ( source_square & TYPE_ROOK ){
            if( source_index == 0 ) ret.black_queen_castling = false;
            if( source_index == 7 ) ret.black_king_castling = false;
        }
    }
    // Capturing a rook on its home square also removes the opponent's corresponding right.
    if( target_square & TYPE_ROOK ){
        if( target_square & COLOR_WHITE ){
            if(target_index == 56) ret.white_queen_castling = false;
            if(target_index == 63) ret.white_king_castling = false;
        }
        else if( target_square & COLOR_BLACK ){
            if(target_index == 0) ret.black_queen_castling = false;
            if(target_index == 7) ret.black_king_castling = false;
        }
    }

    // Counting clock on moves
    if( old_state.map[target_index] || source_square&TYPE_PAWN ){ 
        ret.half_move_clock = 0; 
    } 
    else if (ret.half_move_clock < std::numeric_limits<int>::max()) {
        ++ret.half_move_clock;
    }
    
    // Toggling color turn
    if( old_state.next_color_to_play == COLOR_BLACK ){
        ret.next_color_to_play = COLOR_WHITE;
        if (ret.move_counter < std::numeric_limits<int>::max()) ++ret.move_counter;
    } 
    else {
        ret.next_color_to_play = COLOR_BLACK;
    }

    ret.map[source_index] = 0;
    ret.map[target_index] = old_state.map[source_index];

    const int captured = en_passant_capture_index(old_state, source_index, target_index);
    if (captured >= 0) ret.map[captured] = 0;

    // Promotion
    if( (source_square&TYPE_PAWN) ){
        bool promoting = false;
        if( source_square&COLOR_WHITE && target_index>=0 && target_index<=7 ) promoting = true ;
        if( source_square&COLOR_BLACK && target_index>=56 && target_index<=63 ) promoting = true ;
        if( promoting ) ret.map[target_index] = promotion_unit + (source_square&(COLOR_WHITE+COLOR_BLACK));
    }

    // The passed-over square is available to the opponent for one turn after a double step.
    ret.en_passant_index = -1;
    if (source_square & TYPE_PAWN) {
        const bool white = source_square & COLOR_WHITE;
        const int stride = white ? -8 : 8;
        if (source_index / 8 == (white ? 6 : 1) && target_index == source_index + 2 * stride &&
            !target_square && !old_state.map[source_index + stride]) {
            ret.en_passant_index = source_index + stride;
        }
    }

    // The rook lands on the square the king crossed.
    const int rook = castling_rook_index(old_state, source_index, target_index);
    if (rook >= 0) {
        const int rook_target = (source_index + target_index) / 2;
        ret.map[rook_target] = old_state.map[rook];
        ret.map[rook] = 0;
    }

    return ret;
}
TableState      apply_move( const TableState* ptr_table_state , const char* move ){
    // Check notation here. Firmware can still use this to project a move with rules disabled.
    if (!move || !is_uci_move(move)) return *ptr_table_state;
    const int source_index = get_index_from_notation(move);
    const int target_index = get_index_from_notation(move + 2);
    if (!ptr_table_state->map[source_index] || source_index == target_index) return *ptr_table_state;
    int promotion = 0;
    switch( move[4] ){
        case 'q': promotion = TYPE_QUEEN; break;
        case 'n': promotion = TYPE_KNIGHT; break;
        case 'b': promotion = TYPE_BISHOP; break;
        case 'r': promotion = TYPE_ROOK; break;
        default:  promotion = TYPE_QUEEN; break; // If not specified, consider promotion as queen
    }
    
    return apply_move( ptr_table_state , source_index , target_index , promotion );
}
int64           fill_available_targets( const TableState* ptr_table_state , int player_color ){
    int64 ret = 0;
    for( int y = 0 ; y < 8 ; y++ )
    for( int x = 0 ; x < 8 ; x++ )
    {
        int index = x + 8*y;
        int square = ptr_table_state->map[index];
        if( square && (square&player_color) ){
            if( square & TYPE_PAWN ){
                if( player_color==COLOR_WHITE && y > 0 ){
                    if(x<7) ret |= (1ULL<<(index-7));
                    if(x>0) ret |= (1ULL<<(index-9));
                }
                else 
                if( player_color==COLOR_BLACK && y < 7 ){
                    if(x>0) ret |= (1ULL<<(index+7));
                    if(x<7) ret |= (1ULL<<(index+9));
                }
            } else if( square & TYPE_KNIGHT ){
                int dxs[] = {-2,-2,-1,-1,1,1,2,2};
                int dys[] = {-1,1,-2,2,-2,2,-1,1};
                for( int j = 0 ; j < 8 ; j++ ){
                    int dx = dxs[j] , dy = dys[j];
                    if( x+dx>=0 && x+dx <=7 && y+dy>=0 && y+dy <=7 ){
                        int target_index = (x+dx) + (y+dy)*8;
                        ret |= (1ULL<<target_index);
                    }
                }
            } else if( square & TYPE_ROOK ){
                int dxs[] = {-1,1,0,0};
                int dys[] = {0,0,-1,1};
                for( int j = 0 ; j < 4 ; j++ ){
                    int dx = dxs[j] , dy = dys[j];
                    for( int steps = 1 ; x+dx*steps>=0 && x+dx*steps <=7 && y+dy*steps>=0 && y+dy*steps <=7 ; steps++ ){
                        int target_index = (x+dx*steps) + (y+dy*steps)*8;
                        int target_square = ptr_table_state->map[target_index];
                        if( target_square & player_color ) break;
                        ret |= (1ULL<<target_index);
                        if( target_square && !(target_square & player_color) ) break;
                    }
                }
            } else if( square & TYPE_BISHOP ){
                int dxs[] = {-1,-1,1,1};
                int dys[] = {-1,1,-1,1};
                for( int j = 0 ; j < 4 ; j++ ){
                    int dx = dxs[j] , dy = dys[j];
                    for( int steps = 1 ; x+dx*steps>=0 && x+dx*steps <=7 && y+dy*steps>=0 && y+dy*steps <=7 ; steps++ ){
                        int target_index = (x+dx*steps) + (y+dy*steps)*8;
                        int target_square = ptr_table_state->map[target_index];
                        if( target_square & player_color ) break;
                        ret |= (1ULL<<target_index);
                        if( target_square && !(target_square & player_color) ) break;
                    }
                }
            } else if( square & TYPE_QUEEN ){
                int dxs[] = {-1,1,0,0 , -1,-1,1,1};
                int dys[] = {0,0,-1,1 , -1,1,-1,1};
                for( int j = 0 ; j < 8 ; j++ ){
                    int dx = dxs[j] , dy = dys[j];
                    for( int steps = 1 ; x+dx*steps>=0 && x+dx*steps <=7 && y+dy*steps>=0 && y+dy*steps <=7 ; steps++ ){
                        int target_index = (x+dx*steps) + (y+dy*steps)*8;
                        int target_square = ptr_table_state->map[target_index];
                        if( target_square & player_color ) break;
                        ret |= (1ULL<<target_index);
                        if( target_square && !(target_square & player_color) ) break;
                    }
                }
            } else if( square & TYPE_KING ){
                int dxs[] = {-1,1,0,0 , -1,-1,1,1};
                int dys[] = {0,0,-1,1 , -1,1,-1,1};
                for( int j = 0 ; j < 8 ; j++ ){
                    int dx = dxs[j] , dy = dys[j];
                    if( x+dx>=0 && x+dx <=7 && y+dy>=0 && y+dy <=7 ){
                        int target_index = (x+dx) + (y+dy)*8;
                        ret |= (1ULL<<target_index);
                    }
                }
            }
        }
    }
    return ret;
}
bool            is_king_in_check(const TableState* ptr_table_state , int king_color ){
    const TableState& table_state = *ptr_table_state;
    int king_index=-1;
    for( int i = 0 ; i < 64 && king_index==-1 ; i++ )
        if( table_state.map[i] == (TYPE_KING|king_color) )
            king_index = i;
    if (king_index == -1) return false;
    int opponent_color = ( (king_color == COLOR_BLACK) ?(COLOR_WHITE):(COLOR_BLACK));
    int64 danger_zone = fill_available_targets(ptr_table_state,opponent_color);
    return danger_zone & (1ULL<<king_index);
}
INVALID_REASON  is_move_invalid( const TableState* ptr_table_state , int source_index , int target_index  ){
    const TableState& table_state = *ptr_table_state;
    if (source_index < 0 || source_index >= 64 || target_index < 0 || target_index >= 64)
        return INVALID_UNIT_MOVE;
    if( target_index == source_index ) return SAME_PLACE;

    int source_square = table_state.map[source_index];
    int target_square = table_state.map[target_index];

    if( source_square & target_square & (COLOR_BLACK|COLOR_WHITE) ) return CAPTURING_SAME_COLOR;
    if( target_square & TYPE_KING ) return INVALID_UNIT_MOVE;
    
    int source_x = source_index % 8;
    int source_y = source_index / 8;
    int target_x = target_index % 8;
    int target_y = target_index / 8;
    int delta_x = target_x - source_x;
    int delta_y = target_y - source_y;

    if( !source_square ) return NO_UNIT;

    if( (source_square&COLOR_BLACK) && table_state.next_color_to_play == COLOR_WHITE ) return NOT_PLAYER_TURN;
    if( (source_square&COLOR_WHITE) && table_state.next_color_to_play == COLOR_BLACK ) return NOT_PLAYER_TURN;
    
    if (source_square & TYPE_PAWN) {
        const bool white = (source_square & COLOR_WHITE) != 0;
        const int forward = white ? -1 : 1;
        if (delta_x != 0) {
            if (abs(delta_x) != 1 || delta_y != forward) return INVALID_UNIT_MOVE;
            if (!target_square && en_passant_capture_index(table_state, source_index, target_index) < 0)
                return INVALID_UNIT_MOVE;
        } else {
            if (target_square) return INVALID_UNIT_MOVE;
            if (delta_y != forward &&
                (source_y != (white ? 6 : 1) || delta_y != 2 * forward ||
                 table_state.map[source_index + 8 * forward]))
                return INVALID_UNIT_MOVE;
        }
    }
    else if ( source_square & SQUARE::TYPE_KNIGHT ){
        if( abs(delta_x) + abs(delta_y) != 3 ) return INVALID_UNIT_MOVE;
        if( abs(delta_y) == 3 || abs(delta_x) == 3 ) return INVALID_UNIT_MOVE;
    } 
    else if ( source_square & SQUARE::TYPE_ROOK ){
        if (delta_y != 0 && delta_x != 0) return INVALID_UNIT_MOVE;
        const int delta_direction = delta_x != 0 ? (delta_x > 0 ? 1 : -1) : (delta_y > 0 ? 8 : -8);
        for( int intermediate_index = source_index + delta_direction ; intermediate_index != target_index ; intermediate_index += delta_direction )
            if( table_state.map[intermediate_index] ) return INVALID_UNIT_MOVE;
    } 
    else if ( source_square & SQUARE::TYPE_BISHOP ){
        int delta_direction; // +-7 , +-9
        if( abs(delta_y) != abs(delta_x) ) return INVALID_UNIT_MOVE;
        delta_direction = -9 + 16*(delta_y>0) + 2*(delta_x>0);
        for( int intermediate_index = source_index + delta_direction ; intermediate_index != target_index ; intermediate_index += delta_direction )
            if( table_state.map[intermediate_index] ) return INVALID_UNIT_MOVE;
    } 
    else if ( source_square & SQUARE::TYPE_QUEEN ){
        
        int delta_direction;
        if (delta_x == 0 || delta_y == 0) {
            delta_direction = delta_x != 0 ? (delta_x > 0 ? 1 : -1) : (delta_y > 0 ? 8 : -8);
        } 
        else if( abs(delta_x)==abs(delta_y) ){
            delta_direction = -9 + 16*(delta_y>0) + 2*(delta_x>0);
        } else return INVALID_UNIT_MOVE;
        
        for( int intermediate_index = source_index + delta_direction ; intermediate_index != target_index ; intermediate_index += delta_direction )
            if( table_state.map[intermediate_index] ) return INVALID_UNIT_MOVE;
    
    }
    else if ( source_square & SQUARE::TYPE_KING ){
        const bool short_castling = delta_x > 0;
        const bool rights = source_square & COLOR_WHITE
            ? (short_castling ? table_state.white_king_castling : table_state.white_queen_castling)
            : (short_castling ? table_state.black_king_castling : table_state.black_queen_castling);
        const bool any_castling = rights && castling_rook_index(table_state, source_index, target_index) >= 0;
        if( !any_castling && ( abs(delta_x)>1 || abs(delta_y)>1 ) ) 
            return INVALID_UNIT_MOVE;
        if( any_castling ){
            // The king cannot castle while in check...
            if( is_king_in_check( ptr_table_state , table_state.next_color_to_play ) )
                return INVALID_UNIT_MOVE;
            // ...nor through a square attacked by the opponent.
            int transit_index = source_index + ( (target_index > source_index) ? 1 : -1 );
            TableState transit_state = apply_move( ptr_table_state , source_index , transit_index , TYPE_QUEEN );
            if( is_king_in_check( &transit_state , table_state.next_color_to_play ) )
                return INVALID_UNIT_MOVE;
        }
    } 

    int current_player_color = ptr_table_state->next_color_to_play;
    TableState next_state = apply_move( ptr_table_state , source_index , target_index , TYPE_QUEEN );
    bool king_in_check = is_king_in_check(&next_state,current_player_color);

    if( king_in_check ) return KING_IN_CHECK;
    
    return VALID;
}
INVALID_REASON is_move_invalid(const TableState *position, const char *move) {
    if (!move || !is_uci_move(move)) return INVALID_UNIT_MOVE;
    const int source = get_index_from_notation(move);
    const int target = get_index_from_notation(move + 2);
    const int piece = position->map[source];
    const int promotion_rank = piece & COLOR_WHITE ? 0 : 7;
    const bool promotion = (piece & TYPE_PAWN) && target / 8 == promotion_rank;
    if (promotion != (move[4] != '\0')) return INVALID_UNIT_MOVE;
    return is_move_invalid(position, source, target);
}

INVALID_REASON is_move_invalid(const char *fen_string, const char *move) {
    TableState position;
    if (!get_table_state(fen_string, &position)) return INVALID_FEN_STRING;
    return is_move_invalid(&position, move);
}

const char *apply_move(const char *fen_string, const char *move) {
    TableState before;
    if (!get_table_state(fen_string, &before) || is_move_invalid(&before, move) != VALID)
        return nullptr;
    const auto after = apply_move(&before, move);
    return to_fen_string(&after);
}

void            fill_valid_moves( TableState* ptr_table_state ){
    if( ptr_table_state->first ) return;
    
    for( int y = 0 ; y < 8 ; y++ )
    for( int x = 0 ; x < 8 ; x++ )
    {
        int source_index = x + 8*y;
        unsigned char source_square = ptr_table_state->map[source_index];
        if( source_square & ptr_table_state->next_color_to_play ){
            switch( source_square & ( TYPE_PAWN|TYPE_KNIGHT|TYPE_BISHOP|TYPE_ROOK|TYPE_KING|TYPE_QUEEN ) ){
                case TYPE_PAWN:
                    for( int delta_x = -1 ; delta_x <= 1 ; delta_x ++ )
                    for( int delta_y = -2 ; delta_y <= 2 ; delta_y ++ )
                    if( x+delta_x >= 0 && x+delta_x <= 7 && y+delta_y >= 0 && y+delta_y <= 7 ){
                        int target_index = x+delta_x + 8*(y+delta_y);
                        if( is_move_invalid(ptr_table_state,source_index,target_index) == VALID ){
                            push_available_move(ptr_table_state,source_index,target_index);
                        }
                    }
                    break;
                case TYPE_KNIGHT:
                    for( int delta_x = -2 ; delta_x <= 2 ; delta_x ++ )
                    for( int delta_y = -2 ; delta_y <= 2 ; delta_y ++ )
                    if( x+delta_x >= 0 && x+delta_x <= 7 && y+delta_y >= 0 && y+delta_y <= 7 ){
                        int target_index = x+delta_x + 8*(y+delta_y);
                        if( is_move_invalid(ptr_table_state,source_index,target_index) == VALID ){
                            push_available_move(ptr_table_state,source_index,target_index);
                        }
                    }
                    break;
                case TYPE_BISHOP:
                    for( int delta = 1 ; delta <= 7 ; delta++ )
                    for( int delta_x = -delta ; delta_x <= delta ; delta_x += 2*delta )
                    for( int delta_y = -delta ; delta_y <= delta ; delta_y += 2*delta )
                    if( x+delta_x >= 0 && x+delta_x <= 7 && y+delta_y >= 0 && y+delta_y <= 7 ){
                        int target_index = x+delta_x + 8*(y+delta_y);
                        if( is_move_invalid(ptr_table_state,source_index,target_index) == VALID ){
                            push_available_move(ptr_table_state,source_index,target_index);
                        }
                    }
                    break;

                case TYPE_ROOK:
                    for( int delta_x = -7 , delta_y = 0 ; delta_x <= 7 ; delta_x ++ )
                    if( x+delta_x >= 0 && x+delta_x <= 7 && y+delta_y >= 0 && y+delta_y <= 7 ){
                        int target_index = x+delta_x + 8*(y+delta_y);
                        if( is_move_invalid(ptr_table_state,source_index,target_index) == VALID ){
                            push_available_move(ptr_table_state,source_index,target_index);
                        }
                    }
                    for( int delta_y = -7 , delta_x = 0 ; delta_y <= 7 ; delta_y ++ )
                    if( x+delta_x >= 0 && x+delta_x <= 7 && y+delta_y >= 0 && y+delta_y <= 7 ){
                        int target_index = x+delta_x + 8*(y+delta_y);
                        if( is_move_invalid(ptr_table_state,source_index,target_index) == VALID ){
                            push_available_move(ptr_table_state,source_index,target_index);
                        }
                    }
                    break;

                case TYPE_QUEEN:
                    for( int delta_x = -7 ; delta_x <= 7 ; delta_x ++ )
                    for( int delta_y = -7 ; delta_y <= 7 ; delta_y ++ )
                    if( x+delta_x >= 0 && x+delta_x <= 7 && y+delta_y >= 0 && y+delta_y <= 7 ){
                        int target_index = x+delta_x + 8*(y+delta_y);
                        if( is_move_invalid(ptr_table_state,source_index,target_index) == VALID ){
                            push_available_move(ptr_table_state,source_index,target_index);
                        }
                    }
                    break;
                case TYPE_KING:
                    for( int delta_x = -1 ; delta_x <= 1 ; delta_x ++ )
                    for( int delta_y = -1 ; delta_y <= 1 ; delta_y ++ )
                    if( x+delta_x >= 0 && x+delta_x <= 7 && y+delta_y >= 0 && y+delta_y <= 7 ){
                        int target_index = x+delta_x + 8*(y+delta_y);
                        if( is_move_invalid(ptr_table_state,source_index,target_index) == VALID ){
                            push_available_move(ptr_table_state,source_index,target_index);
                        }
                    }
                    // Castling is the only king move beyond the neighboring squares.
                    for (int delta_x : {-2, 2}) {
                        if (x + delta_x < 0 || x + delta_x >= 8) continue;
                        const int target = source_index + delta_x;
                        if (is_move_invalid(ptr_table_state, source_index, target) == VALID)
                            push_available_move(ptr_table_state, source_index, target);
                    }
                    break;

            }
        }
    }
}

bool            is_check_mate( TableState* ptr_table_state ){
    if( is_king_in_check(ptr_table_state,ptr_table_state->next_color_to_play) == false ) return false;
    fill_valid_moves( ptr_table_state );
    return ptr_table_state->first == nullptr;
}
bool            is_check_mate( const char* fen_string ){
    TableState ts;
    return get_table_state(fen_string, &ts) && is_check_mate(&ts);
}

// A material-based test for whether the given side can ever give mate.
// The defender's pieces can help by blocking its own king's escape squares.
bool has_insufficient_mating_material(const TableState &position, int color) {
    int own_pieces = 0;
    int opposing_pieces = 0;
    int own_knights = 0;
    int bishop_square_colors = 0;
    for (int index = 0; index < 64; ++index) {
        const int square = position.map[index];
        if (square & color) {
            if (square & (TYPE_PAWN | TYPE_ROOK | TYPE_QUEEN)) return false;
            own_pieces |= square;
            if (square & TYPE_KNIGHT) ++own_knights;
        } else {
            opposing_pieces |= square;
        }
        if (square & TYPE_BISHOP) bishop_square_colors |= 1 << ((index / 8 + index % 8) % 2);
    }

    if (own_knights) {
        // A lone knight cannot mate a king supported only by queens. Two knights can mate.
        return own_knights == 1 && !(own_pieces & TYPE_BISHOP) &&
               !(opposing_pieces & (TYPE_PAWN | TYPE_ROOK | TYPE_KNIGHT | TYPE_BISHOP));
    }
    if (own_pieces & TYPE_BISHOP) {
        // Bishops confined to one square color cannot mate without a defending pawn or knight.
        return bishop_square_colors != 3 && !(opposing_pieces & (TYPE_PAWN | TYPE_KNIGHT));
    }
    return true;  // A bare king cannot give check.
}

// A short forced line can exhaust the mating material even when the current
// position contains a major piece. Multiple replies require a wider search.
bool cannot_mate_in_forced_line(const TableState &position, int color, int remaining = 4) {
    if (has_insufficient_mating_material(position, color)) return true;
    if (remaining == 0) return false;

    TableState replies = position;
    fill_valid_moves(&replies);
    const auto *move = replies.first;
    if (!move) {
        return !is_king_in_check(&replies, replies.next_color_to_play) ||
               replies.next_color_to_play == color;
    }
    if (move->next) return false;
    const int piece = replies.map[move->source_index];
    const int promotion_rank = piece & COLOR_WHITE ? 0 : 7;
    // The generator stores promotion targets once, but there are four possible replies.
    if ((piece & TYPE_PAWN) && move->target_index / 8 == promotion_rank) return false;
    const auto after = apply_move(&replies, move->source_index, move->target_index, TYPE_QUEEN);
    return cannot_mate_in_forced_line(after, color, remaining - 1);
}

DRAW_REASON     get_draw_reason( TableState* ptr_table_state ){
    // Checkmate on the final halfmove takes precedence over the 75-move draw.
    if (ptr_table_state->half_move_clock >= 150) {
        return is_check_mate(ptr_table_state) ? DRAW_REASON::NO_DRAW : DRAW_REASON::SEVENTYFIVE_MOVES;
    }

    if (has_insufficient_mating_material(*ptr_table_state, COLOR_WHITE) &&
        has_insufficient_mating_material(*ptr_table_state, COLOR_BLACK)) {
        return DRAW_REASON::INSUFFICIENT_MATERIAL;
    }

    fill_valid_moves(ptr_table_state);
    if( !is_king_in_check(ptr_table_state,ptr_table_state->next_color_to_play) && ptr_table_state->first==nullptr )
        return DRAW_REASON::STALEMATE;

    if (ptr_table_state->first && !ptr_table_state->first->next &&
        cannot_mate_in_forced_line(*ptr_table_state, COLOR_WHITE) &&
        cannot_mate_in_forced_line(*ptr_table_state, COLOR_BLACK)) {
        return DRAW_REASON::INSUFFICIENT_MATERIAL;
    }
    return DRAW_REASON::NO_DRAW;
}

}

#endif
