# Technical documentation

[Back to the project overview and installation instructions](../README.md)

## Contents

- [System architecture](#system-architecture)
- [Startup and sensor readings](#startup-and-sensor-readings)
- [Shared position state](#shared-position-state)
- [Local game flow](#local-game-flow)
- [Online play with Lichess](#online-play-with-lichess)
- [AppDaemon adapter](#appdaemon-adapter)
- [MQTT interface](#mqtt-interface)
- [Tests and troubleshooting](#tests-and-troubleshooting)

## System architecture

The board has two modes. In a local game, the ESP32 processes moves and runs the clocks. In an online game, Lichess manages the game. The firmware maintains a confirmed position for moves played on the physical board and reconciles it with the Lichess move list.

```mermaid
flowchart LR
    Hardware["Hall sensors and clock buttons"] --> FW["ESP32 and ESPHome"]
    FW --> Display["OLEDs, LEDs, and buzzer"]
    FW --> Web["ESPHome web interface and native API"]
    FW <-->|"MQTT"| Broker["MQTT broker"]
    Broker <-->|"MQTT"| Adapter["AppDaemon with LichessApiHandler"]
    Adapter <-->|"Board API and event streams"| Lichess["Lichess"]
```

ESPHome Device Builder in Home Assistant configures, builds, and flashes the firmware and displays device logs. AppDaemon runs as a separate service. Its workers maintain the online connections and execute Lichess commands. The ESP32 serves its web interface on port `80`. [Firmware](../chessboard.yaml) · [AppDaemon entry point](../ha_lichess_adapter/LichessApiHandler.py)

## Startup and sensor readings

### Boot and starting position

The firmware targets `esp32dev` with ESP-IDF. `reset_current_game_values` resets the position model, PGN, game state, online synchronization, and clocks. Other startup actions initialize the displays and account selection. `update_lichess_token` waits until both ESPHome selects have published their initial values because their callbacks can run separately. On MQTT connection, the firmware republishes account information and requests the game state. Wi-Fi and MQTT reconnect in the background without rebooting a running local game.

When idle, `initial_position_state_update` checks the starting position against the sensed occupancy. Both starting ranks for each side must be occupied, and all squares between them must be empty. Players place the correct pieces on their starting squares. A non-finite reading or an ADC bank stuck low invalidates the whole scan. The firmware retains the previous occupancy and drift estimate until a valid scan. During play, the same large occupancy change must persist over three valid scans to count as a board reset. When the firmware detects a complete starting position again in local mode, `reset_at_initial_position` checks it after two seconds and resets the board for a new game if it is still idle. [Startup and reset logic](../chessboard.yaml)

### Hardware in the firmware configuration

| Component | Connection or address | Function |
| --- | --- | --- |
| Analog multiplexers | Select lines `GPIO14`, `GPIO25`, `GPIO26`, `GPIO27` | Select one of 16 channels. The firmware reads four analog values per channel. |
| ADC | `GPIO34`, `GPIO35`, `GPIO36`, `GPIO39` | Read the Hall sensor voltages. |
| Main I²C bus | SDA `GPIO21`, SCL `GPIO22`, `200 kHz` | Connects the I²C multiplexers and White's GPIO expander. |
| Black-side TCA9548A | `0x70` | Channel `7` goes to Black's OLED and channel `2` goes to Black's PCF8574. |
| White-side TCA9548A | `0x77` | Channel `7` goes to White's OLED. |
| Two SSD1306 OLEDs | Each uses `0x3C` behind its respective I²C multiplexer | Display the clock, menu, and messages. |
| PCF8574 expanders | Black at `0x20` behind channel `2`, White at `0x27` on the main bus | Read buttons and drive status LEDs. |
| Buzzer | `GPIO4` | Signals move prompts, notifications, and the end of a game. |

### From voltage to square occupancy

1. `update_all_hall_sensors` steps through all 16 multiplexer settings. After each switch, the firmware waits `2 ms` by default and reads the four ADC inputs using `40` samples each.
2. `hall_sensor_order` maps the hardware read order to the 64 squares in the chess model. `voltage_field_offset` corrects the baseline for each square, and `voltage_field_drift` accounts for the current shared drift.
3. `update_raw_position_current` compares the magnitude of the corrected voltage with the threshold for each square. The threshold and the sign yield `raw_position_current` values of `+1` for White, `-1` for Black, and `0` for empty. The firmware updates its drift estimate from the squares it identifies as empty in that scan.
4. The board scans every `500 ms` by default when idle. During play, `main_loop` starts every `300 ms` by default. A clock press is confirmed against a fresh complete scan. If the measured occupancy has changed, the preview is re-evaluated and any old confirmation is discarded. Diagnostics track scan and processing times, among other values, along with voltage bounds for occupied and empty squares.

Model indices run row by row from `a8` at index `0` to `h1` at index `63`. Hall readings provide occupancy and color. The model gets the initial piece types from the starting position and tracks them through subsequent moves. [Sensor configuration and sampling scripts](../chessboard.yaml)

## Shared position state

| Value | Contents and lifetime |
| --- | --- |
| `raw_position_current` | Last complete occupancy reading from the physical board. |
| `game_position().committed` | Confirmed position as a `chess_validator::TableState`. It contains the piece types and colors on the 64 squares, side to move, four castling rights, en passant target, halfmove clock, and fullmove number. |
| `game_position().preview` | Optional `BoardMove` with the candidate position, UCI move, PGN text, and any detected result. The preview is cleared when the move is committed, the pieces are restored, or the sensor readings cease to match a valid candidate. |
| `fen_position_history` | Keys for confirmed local positions used to detect repetitions. |
| `lichess_server_moves` and `lichess_played_moves` | The complete server-confirmed move list and the online moves already confirmed on the physical board. |

The firmware and validator share `TableState`. `apply_move` moves the pieces and updates the side to move and the other position fields in one operation. FEN output serializes the confirmed position directly. In local play, the web board and the latest PGN move display can show a preview before confirmation. The PGN move history grows when a move is committed. With rule checking enabled, the firmware uses standard algebraic notation (SAN) and disambiguates pieces by their other legal moves. [Position model](../chess_validator.h) · [Firmware helpers](../chessboard_logic.h)

### Move recognition and rule checks

`compare_board` compares the confirmed color on each square with the sensor readings. `prepare_board_move` derives candidate source and destination squares and applies the move to a copy of the position. The resulting occupancy must match the sensor readings on all 64 squares. When validation is enabled or a Lichess move is expected, `is_move_invalid` also checks movement rules, obstructions, and king safety. The firmware uses the same resulting position to detect check, checkmate, and supported automatic draws.

| Move | What the firmware expects |
| --- | --- |
| Quiet move | A piece of the side to move disappears from the source square and appears on the destination. |
| Capture | The destination changes to the moving player's color, and the source square becomes empty. |
| Castling | Both the king and rook reach their destination squares. With validation enabled, castling rights and the rules for clear and safe king squares also apply. |
| En passant | The moving pawn reaches the en passant target, and the opposing pawn disappears from the adjacent square. |
| Promotion | The occupancy shows a pawn move to the last rank. The piece type comes from the `Promotion to` setting or the suffix of an expected Lichess move, such as `a7a8n`. |

When a scan sees the king on its castling destination while the rook is still on its original square, the firmware remembers the king's move. If the rook then ends up on the king's old square, the board keeps the LED red and displays `Finish castling`. If both pieces move between scans, that final pattern has the same occupancy as an ordinary rook move.

While a piece is in the player's hand, the readings usually describe an incomplete move. During play, blue indicates the side to move, green indicates a recognized valid move, and red indicates a position change without a valid candidate. The OLED can also show the reason for an illegal move. Disabling `Move validator` in local play allows simple free moves that the sensors can still recognize. Rule checks remain active for an expected Lichess move. [Move recognition and special moves](../chessboard_logic.h) · [LED and OLED scripts](../chessboard.yaml)

### FEN, UCI, and PGN example

For the opening move `e2e4`, the sensors show `e2` becoming empty and `e4` becoming occupied by White. The validator knows from the starting position that there was a white pawn on `e2`. The UCI move `e2e4` uses the two square coordinates. The PGN move text is `e4`. The confirmed position has the following FEN.

```text
rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 1
```

Black is to move, and all four castling rights still apply. The pawn crossed `e3` during its two-square advance. The pawn move resets the halfmove clock to `0`, and the fullmove number remains `1` until Black plays. The repetition key includes the en passant target only when the position allows a legal en passant capture. The FEN and repetition key can therefore have different en passant fields. [Move application and FEN](../chess_validator.h) · [Repetition key](../chessboard_logic.h)

## Local game flow

1. Once the board sensors match the starting position, either clock button starts a local game. White moves first.
2. `main_loop` compares the last complete scan with the confirmed position and any preview. Restoring the confirmed occupancy clears the preview. For a new occupancy pattern, `move_validator` creates a preview if it recognizes a valid move.
3. The moving side's clock button records the press time. If the preview was absent, the firmware scans immediately. If a preview was already present, the next scan must still match it. Once the scan confirms a legal move, `store_move` deducts that side's thinking time up to the press. If its clock was already at zero, the firmware ends the game.
4. When a move is committed, the resulting position replaces the confirmed position. The move text, FEN, board display, and repetition history update. If the game continues, the side that just moved receives the configured increment. The next clock update deducts time from the new side to move starting at the same press.
5. During a local game, `Set` opens the menu, deducts elapsed time, and clears the preview when pausing. `Back` resumes the game and restarts time accounting.

The clocks store milliseconds. `settle_clock` deducts the time elapsed since the previous update and keeps the remaining time at or above zero. A separate one-second interval refreshes the displays. The displayed time rounds a partial second up. [Clock helpers](../chessboard_logic.h) · [Game scripts](../chessboard.yaml)

When a local clock reaches zero, the firmware checks the opponent's mating material in the last confirmed position and any short forced sequence of replies. A bare king or other insufficient mating material gives a draw. Lichess decides the result of online games. [Material evaluation](../chess_validator.h) · [Game scripts](../chessboard.yaml)

### Game end and export

`inform_game_over` stops the game, updates the result display and LEDs, clears the preview, and updates the PGN output. The move validator recognizes checkmate, stalemate, certain insufficient-material positions, and the 75-move rule after 150 halfmoves without a pawn move or capture. Players can claim the third repetition or the 50-move rule in the menu. The claim can refer to the current position or to a legal intended move set on the board without pressing the clock. The fifth repetition ends the game automatically. Pawn moves and captures start a new segment of the history. The material check also follows short forced lines with exactly one legal reply at each step. Positions that require a wider search are outside the forced-line check.

`create_full_pgn` adds the required PGN headers and the time control. The date comes from the game start, with separate UTC fields when the device had synchronized its wall clock. The firmware exposes the PGN history in segments through text sensors and can send the full PGN through Telegram. Automatic delivery at game end applies to local games with at least one confirmed move. The web interface also offers a manual action. HTTPS certificate verification is enabled, and a delivery failure is shown on the displays. [Game end and export](../chessboard.yaml) · [Draw checks](../chess_validator.h)

## Online play with Lichess

### Starting a game

`New Lichess Game` checks the starting position and MQTT connection. `lichess_create_new_game` sends a `createGame` request with the time control, opponent, color, and rated setting. Depending on the selection, the adapter issues a direct challenge, creates an AI game, or posts a seek. `createdGameId` reports the outcome of that request. For a direct challenge, its ID may initially identify the pending challenge. `gameStart` supplies the actual game ID and the player's color.

The firmware protects active and paused local games. External or recovered online games can be taken over through the Resume online game menu item. Accepted starts require standard chess and a supported starting position. A public seek can be canceled from the menu and uses a separate connection from game commands. At game start, the firmware resets the position model to the starting position, sends the game ID to the adapter, and waits for the confirmed move list. `gameFull` carries the full game state, and `gameState` supplies later updates. Both contain the complete move list. The firmware takes the clock times from these messages. After the first two halfmoves, the board uses the length of the server move list to determine which clock runs between updates. [Firmware online scripts](../chessboard.yaml) · [Lichess API calls](../ha_lichess_adapter/lichess_helpers.py)

The board displays incoming standard chess challenges when idle. With the pieces in their starting position, the player can use `Accept challenge` to accept the displayed challenge. For Arena play, the adapter matches the name, tournament status, and time control against official Lichess tournaments. After successfully joining, the firmware keeps the tournament ID to rejoin later. This ID is separate from the current game ID. An Arena game also starts on the board through `gameStart`. [Menu and event handling](../chessboard.yaml) · [Arena selection](../ha_lichess_adapter/lichess_helpers.py)

### Playing your move at the board

1. The sensor readings and validator yield a move preview. The clock button triggers `store_move`. If the physical board has caught up with the server move list, the script calls `lichess_make_move`.
2. The firmware sends `makeMove` with the UCI move, game ID, and `request_id`. When both players are at the board and the second player has a configured account, the firmware sends `makeMoveOpponent` for that player's turn and the adapter uses the second account.
3. The move stays pending, and the firmware waits before recognizing further moves. `moveResult` reports the result of the API call. The firmware commits the move when `gameState` or `gameFull` contains the pending move at the next index in the confirmed move list.
4. `store_move` commits the resulting position and appends the move to `lichess_played_moves`. The clock times come from the Lichess updates and include the increment applied by the server.

```mermaid
sequenceDiagram
    participant F as ESPHome
    participant M as MQTT broker
    participant A as AppDaemon
    participant L as Lichess
    F->>F: Recognize the move preview and process the clock button
    F->>M: api_call with UCI move and request_id
    M->>A: Deliver the API request
    A->>L: Submit the move through the Board API
    par API response
        A-->>M: moveResult
        M-->>F: API call result
    and Confirmed move list
        L-->>A: gameState or gameFull
        A-->>M: Normalized move list and clock times
        M-->>F: Game state
    end
    F->>F: Commit the preview when the next server move matches
```

The API response and the board stream update can arrive in either order. The firmware uses the move list to commit the move and the game ID and `request_id` to associate error responses with the pending request. [Move submission and synchronization](../chessboard.yaml) · [API worker](../ha_lichess_adapter/lichess_components.py)

### Opponent moves and recovery

When the server move list is longer than the list of moves already made on the physical board, `lichess_show_next_move` displays the next move in SAN on one large line. SAN uses the last confirmed position to distinguish pieces that can reach the same square, as in `Rad1`. The firmware tracks the original UCI move for matching the sensor readings. If SAN cannot be calculated from the confirmed position, the display falls back to UCI. Once the sensor readings match the resulting position, `store_move` commits it automatically. After reconnecting, the same process lets the player catch up with multiple moves already recorded by the server.

| Situation | Firmware behavior |
| --- | --- |
| MQTT connection interrupted | The firmware clears `lichess_snapshot_ready` and waits for a new game state before processing further online moves. It requests a fresh state on reconnect. |
| Pending move without confirmation | After at least 15 seconds, the synchronization task, which runs every three seconds, requests a fresh full state with `refresh: true`. A `moveResult` of `unknown` schedules this check for the next interval. |
| Move rejected or next server move differs | The firmware clears the preview and displays `Move not confirmed` and `Restore last position`. The player restores the last confirmed occupancy. A requested full state that still lacks the pending move can also trigger recovery. |
| Server and physical move lists have diverged | If the physical move list is no longer a prefix of the active server list, the firmware stops recognizing local moves and asks for the starting position. It then resets the physical move list and prompts the player to replay the confirmed server moves in sequence. An accepted takeback can trigger this. |
| Lichess reports the game has ended | The firmware processes any matching pending move in the terminal game state before ending the game. It builds the online PGN from the confirmed server history so the final opponent move is included even if it has yet to be replayed physically. A game-ending `gameFinish` event from the account stream serves as a fallback after two seconds, leaving time for the board stream to confirm the final move. |

Synchronization starts from the standard starting position and follows a sequence of UCI moves. The Lichess account stream filters out start events for games that already have a last move. The reconnect flow described here applies to an online game whose ID the running device already knows. [Recovery on the ESP32](../chessboard.yaml) · [Account event filtering](../ha_lichess_adapter/lichess_helpers.py)

## AppDaemon adapter

At startup, `LichessApiHandler` registers every MQTT handler before starting the network loop. It sends `adapterReady` when it connects. Status, token updates, and game ID can arrive in different orders. `_start_ready_workers` starts each eligible worker once the board is online and the worker has its required session and, where applicable, a valid game ID.

| Component | Purpose |
| --- | --- |
| `MqttGateway` | Connects to the broker through Paho, subscribes to topics, and dispatches messages to handlers. It skips retained commands on `api_call` when subscribing. |
| `LichessClientPool` | Manages separate Lichess sessions for API calls and board streams for the accounts involved. The adapter closes the affected sessions when accounts change. |
| `LichessWorkerEvent` | Reads the main account's event stream and forwards relevant game starts, game results, and incoming challenges. |
| `LichessWorkerBoard` | Reads the game stream for an active game ID. The main account sees both sides of the game and publishes normalized game states. The optional second account is used only for actions by the opponent who is physically present and matched when the game starts. |
| `LichessWorkerApi` | Queues commands and runs them in order within one worker run. Each entry captures the account sessions, game ID, and the game generation for game-specific commands. After a game or session change, the worker can check whether a queued move still belongs to the current context. |

Results and errors from an in-flight call are discarded if its game or account changes before it completes. The board and account streams attempt to reconnect every three seconds after an interruption. Replacing a stream cancels its pending HTTP read and closes its response. Initial MQTT connection attempts and later reconnects run in the background. A change of game ID or account stops the affected streams. On `offline` or MQTT disconnection, the adapter clears its board state, stops workers, and closes sessions. [Adapter coordination](../ha_lichess_adapter/LichessApiHandler.py) · [Workers and MQTT](../ha_lichess_adapter/lichess_components.py)

## MQTT interface

All topics share the `chessboard/` prefix. ESPHome receives responses through an MQTT text sensor, appends them to `lichess_queue`, and processes them in order through `lichess_drain_queue` and `lichess_handle_response`.

| Topic | Direction | Payload |
| --- | --- | --- |
| `chessboard/status` | Board → adapter | ESPHome device status `online` or `offline` |
| `chessboard/token_main` | Board → adapter | Main account update with `token` and `user_id` |
| `chessboard/token_opponent` | Board → adapter | Equivalent update for the optional second account |
| `chessboard/game_id` | Board → adapter | `game_id`, using `idle` as the idle value. The optional `refresh: true` field restarts the main board stream to obtain a fresh game state. |
| `chessboard/api_call` | Board → adapter | `type`, `request_id`, and command-specific fields. Game-specific commands use `game_id`. Move requests also include `move` in UCI notation. |
| `chessboard/response` | Adapter → board | `adapterReady`, account and challenge events, API responses, and confirmed game states |

The following move request uses a fictional game ID and request identifier.

```json
{"type": "makeMove", "game_id": "abcd1234", "move": "e2e4", "request_id": "example-request"}
```

The adapter reports `success`, `failed`, or `unknown` through `moveResult`. An HTTP 4xx rejection yields `failed`. A transport or server error can leave the outcome of the server request uncertain, so the adapter reports `unknown` and the firmware requests a fresh full game state.

`reduce_response_board` maps Lichess `gameFull` and `gameState` to the same core fields. In a Lichess `gameFull` message, the game state is nested. Both MQTT variants use `id` for the game ID, `state` for game status, and `moves` for the complete space-separated UCI move list. `wtime_ms` and `btime_ms` contain the available clock times in milliseconds. `win` is `w` or `b` when a winner is supplied. The payload also carries flags for draw offers and takeback requests.

The following example shows a normalized game state after the first move in a 15+10 game.

```json
{
  "type": "gameState",
  "id": "abcd1234",
  "state": "started",
  "moves": "e2e4",
  "n": 1,
  "last": "e2e4",
  "wtime_ms": 907500,
  "btime_ms": 900000,
  "win": "",
  "wdraw": 0,
  "bdraw": 0,
  "wback": 0,
  "bback": 0
}
```

When a game state arrives, the firmware checks the game ID and UCI syntax. The full move list lets it compare prefixes and match a pending move. [Firmware MQTT scripts](../chessboard.yaml) · [Message conversion](../ha_lichess_adapter/lichess_helpers.py) · [Adapter topics](../ha_lichess_adapter/LichessApiHandler.py)

## Tests and troubleshooting

### Automated coverage

| Test file | Coverage |
| --- | --- |
| [test_chessboard.cpp](../tests/test_chessboard.cpp) | Sensor occupancy and move previews, special moves, FEN counters, checkmate and draws, repetition, clock helpers, and prefix comparison. |
| [test_firmware_flow.py](../tests/test_firmware_flow.py) | Compiles `main_loop` and `store_move` from the YAML with test implementations of the ESPHome components. Checks the preview before commit, clock increments, and move application after matching online confirmation. |
| [test_adapter.py](../tests/test_adapter.py) | Checks message conversion, request variants, error responses, different MQTT startup sequences, retained commands, and worker changes. |

The test commands are in the [project overview](../README.md#validate-and-test-locally). An ESPHome build also checks that the YAML and C++ headers compile together for the ESP32. Verify actual sensor sampling, OLEDs, buttons, LEDs, and network behavior on the device.

### Troubleshooting by layer

| Symptom | What to check |
| --- | --- |
| The ESP32 fails to join Wi-Fi after flashing | Open the serial log over USB and reset the ESP32. Check whether the bootloader loads the app, whether an `abort()` or repeated resets occur, and whether startup reaches Wi-Fi association. Check the router for an assigned IP address. The default log level is `ERROR`. Use `DEBUG` temporarily for more detail during diagnosis. |
| I²C errors during startup | The external I²C devices are absent when the ESP32 is connected to the PC on its own. Also check the serial log with the ESP32 installed in the board and compare the reported addresses with the hardware table. If the assembled board shows the errors, check power, SDA and SCL, connectors, and the routes behind the multiplexers. |
| The starting position is missed or a square reads incorrectly | Check the reported occupancy and color of the problem square and look for stray occupancy on the middle ranks. The relevant firmware settings are `hall_sensor_order`, `voltage_field_offset`, and `voltage_field_detection_threshold`. Diagnostics also report the square with the largest deviation. |
| The LEDs indicate an invalid move | Restore the last confirmed occupancy and complete the move. For castling, put both the king and rook on their destinations. For en passant, remove the captured pawn. The OLED may show the reason for a rule violation. |
| Local play works, but Lichess is unreachable | Check the MQTT connection and TLS settings of both clients, then verify `adapterReady`, device status, the game ID, and receipt of `gameFull` or `gameState`. The game state messages confirm that the Lichess game stream is working. |
| An online move stays pending | Compare the game ID and `request_id` in `moveResult` and check the next UCI move in the server list. Follow `Restore last position` if displayed. With `Set initial position`, restore the starting position and then replay the confirmed move sequence. |

To test the status handler in an isolated test environment, publish `offline` to `chessboard/status` after starting the adapter. The expected log entry is `Chessboard is offline in LichessApiHandler`. In a live game, the same message triggers session cleanup. [Repository instructions and local smoke test](../AGENTS.md)
