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
| Lichess accounts | `chessboard_player_0` through `chessboard_player_5`, `chessboard_token_0` through `chessboard_token_5`, `chessboard_secret_key` |
| Opponents and menu presets | `chessboard_opponent_0` through `chessboard_opponent_6`, `chessboard_preset_0` through `chessboard_preset_3` |
| ESPHome web interface | `chessboard_web_username`, `chessboard_web_password` |
| Telegram PGN export | `telegram_cheesboard_url`, `telegram_cheesboard_chat_id_a`, `telegram_cheesboard_chat_id_b` |

For older installations, rename the lettered keys in order, starting with `a` → `0`, and supply the additional numbered slots. Give each option a distinct value so ESPHome can identify the selected account or opponent. In the ESPHome secrets file, write the token and shared-key values as quoted C++ strings, for example `'"example-value"'`. In the AppDaemon secrets file, use the same shared key without the embedded double quotes. Set the web credentials before validating or flashing. For Telegram export, use an HTTPS endpoint with a certificate trusted by ESPHome.

The Telegram keys are spelled `cheesboard` in the firmware. Keep credentials, tokens, and the local `secrets.yaml` in the deployment environment.

After startup, the ESPHome web interface shows game settings, the board, PGN, FEN, clock times, and Lichess status. To start a local game, set up both sides in the starting position and press either clock button. White moves first.

## Set up AppDaemon for Lichess

1. Copy the three Python files from [ha_lichess_adapter/](ha_lichess_adapter/) into AppDaemon's apps directory and register the app using the entry in [apps.yaml](ha_lichess_adapter/apps.yaml).
2. Install the Python dependencies from [requirements.txt](ha_lichess_adapter/requirements.txt) in the AppDaemon runtime.
3. Set the same `chessboard_secret_key` as the board in the `/config/secrets.yaml` visible to AppDaemon. Add a nested `mqtt` section with `host`, `port`, `username`, `password`, and optionally `client_id`. For a TLS broker, set `mqtt_tls: true` in the same `mqtt` section. The adapter reads the CA certificate from `/config/mqttcert.pem` by default. Set `mqtt_ca_cert` to use a different path.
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

The host tests cover chess rules, selected firmware lambdas, and the adapter's behavior with test data. GitHub Actions also builds ESPHome with generated fixture values. Use the physical board to check boot, Wi-Fi, square mapping, displays, buttons, and communication with a running broker. If I²C devices are missing, check the SDA/SCL wiring, pull-ups, and response at the configured 200 kHz. The web interface reports whether the last Hall scan was valid.

## License

The repository contains the [GNU General Public License, version 3](LICENSE).
