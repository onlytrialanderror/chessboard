# Electronic Chessboard

This project runs a physical chessboard on an ESP32 with ESPHome. Hall sensors detect the occupancy of all 64 squares. The firmware recognizes moves, checks them against the rules of standard chess, and controls the clocks, OLED displays, and LEDs. The ESP32 handles local games on its own. For online games, an AppDaemon adapter connects the board to Lichess over MQTT.

The [technical documentation](docs/architecture.md) follows a move from the Hall sensors to the confirmed position and covers local play, Lichess synchronization, and troubleshooting.

## Project files

| File | Purpose |
| --- | --- |
| [chessboard.yaml](chessboard.yaml) | ESPHome configuration, hardware interfaces, controls, and game flow |
| [chess_validator.h](chess_validator.h) | Position model, FEN, move rules, and position updates |
| [chessboard_logic.h](chessboard_logic.h) | Shared game state, move recognition from sensor readings, and clock and Lichess helpers |
| [ha_lichess_adapter/apps.yaml](ha_lichess_adapter/apps.yaml) | Registers the Lichess adapter with AppDaemon |
| [LichessApiHandler.py](ha_lichess_adapter/LichessApiHandler.py) | Coordinates MQTT status, accounts, sessions, and workers |
| [lichess_components.py](ha_lichess_adapter/lichess_components.py) | MQTT client, Lichess sessions, event streams, and API request queue |
| [lichess_helpers.py](ha_lichess_adapter/lichess_helpers.py) | Lichess API calls and conversion of responses to the board's MQTT format |
| [tests/](tests/) | Automated tests for chess rules, firmware flow, and the adapter |

## Set up the firmware

1. Place `chessboard.yaml`, `chess_validator.h`, and `chessboard_logic.h` alongside one another in the ESPHome Device Builder configuration directory.
2. Add the values referenced by `!secret` in `chessboard.yaml` to that directory's `secrets.yaml`. The table lists the key names by purpose. ESPHome also resolves the references used by optional features during validation.
3. Validate and install `chessboard.yaml` through ESPHome Device Builder. Use a serial USB connection for the first installation or when the device is unreachable. Once the device joins Wi-Fi and ESPHome OTA is working, Device Builder can install updates wirelessly.

| Configuration | ESPHome secret keys |
| --- | --- |
| Wi-Fi | `wifi_ssid`, `wifi_password` |
| MQTT | `mqtt_broker`, `mqtt_port`, `mqtt_user`, `mqtt_password` |
| Lichess accounts | `chessboard_player_a` through `chessboard_player_d`, `chessboard_token_a` through `chessboard_token_d`, `chessboard_secret_key` |
| Opponents and menu presets | `chessboard_opponent_a` through `chessboard_opponent_g`, `chessboard_preset_a` through `chessboard_preset_c` |
| Telegram PGN export | `telegram_cheesboard_url`, `telegram_cheesboard_chat_id_a`, `telegram_cheesboard_chat_id_b` |

The Telegram keys are spelled `cheesboard` in the firmware. Keep credentials, tokens, and the local `secrets.yaml` in the deployment environment.

After startup, the ESPHome web interface shows game settings, the board, PGN, FEN, clock times, and Lichess status. To start a local game, set up both sides in the starting position and press either clock button. White moves first.

## Set up AppDaemon for Lichess

1. Copy the three Python files from [ha_lichess_adapter/](ha_lichess_adapter/) into AppDaemon's apps directory and register the app using the entry in [apps.yaml](ha_lichess_adapter/apps.yaml).
2. Install the Python dependencies from [requirements.txt](ha_lichess_adapter/requirements.txt) in the AppDaemon runtime.
3. Set the same `chessboard_secret_key` as the board in the `/config/secrets.yaml` visible to AppDaemon. Add a nested `mqtt` section with `host`, `port`, `username`, `password`, and optionally `client_id`. For a TLS broker, set `mqtt_tls: true`. The adapter reads the CA certificate from `/config/hivemq.pem` by default. Set `mqtt_ca_cert` to use a different path.
4. Connect the firmware and adapter to the same MQTT broker. The current firmware configuration enables MQTT TLS and certificate verification. The firmware and adapter each read their own MQTT settings.

## Validate and test locally

The firmware requires the local configuration values described above. To build it outside ESPHome Device Builder, run these commands from the repository root.

```sh
esphome config chessboard.yaml
esphome compile chessboard.yaml
```

The host tests require Python 3.12 and a C++17 compiler. The commands place the virtual environment and test executable beside the repository.

```sh
python3.12 -m venv ../chessboard-adapter-venv
../chessboard-adapter-venv/bin/python -m pip install -r ha_lichess_adapter/requirements.txt
../chessboard-adapter-venv/bin/python -B -m unittest discover -s tests -v
g++ -std=c++17 -funsigned-char -Wall -Wextra -I . tests/test_chessboard.cpp -o ../test_chessboard
../test_chessboard
```

The host tests cover chess rules, selected firmware lambdas, and the adapter's behavior with test data. Use the physical board to check boot, Wi-Fi, square mapping, displays, buttons, and communication with a running broker.

## License

The repository contains the [GNU General Public License, version 3](LICENSE).
