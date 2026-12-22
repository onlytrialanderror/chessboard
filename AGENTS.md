# Arbeitsanweisungen für das Schachbrett

## Aufbau

- [chessboard.yaml](chessboard.yaml) ist der Einstiegspunkt für die Firmware. Die ESPHome-Konfiguration verwendet `esp32dev` mit ESP-IDF und steuert Hall-Sensoren, Anzeigen, Tasten, LEDs und Schachuhren.
- [chess_validator.h](chess_validator.h) wird in die Firmware eingebunden und enthält die lokale Schachzugprüfung.
- [ha_lichess_adapter/apps.yaml](ha_lichess_adapter/apps.yaml) registriert die AppDaemon-App [LichessApiHandler](ha_lichess_adapter/LichessApiHandler.py). [lichess_components.py](ha_lichess_adapter/lichess_components.py) enthält MQTT-Gateway, Client-Pool und Worker. [lichess_helpers.py](ha_lichess_adapter/lichess_helpers.py) enthält Hilfsfunktionen für MQTT-Nutzdaten und Lichess-Aufrufe.

## Änderungen

- Prüfe Änderungen an MQTT-Themen oder JSON-Feldern in Firmware und Adapter zusammen. Die Firmware sendet unter `chessboard/` unter anderem `api_call`, `game_id`, `token_main`, `token_opponent` und `status`. Antworten kommen über `chessboard/response`. Verfolge bei API-Aufrufen auch die Zuordnung über `request_id`.
- Berücksichtige beim Ändern der Bootlogik, dass ESPHome-Template-Selects ihre Anfangswerte einzeln veröffentlichen und dabei `on_value` auslösen. `update_lichess_token` prüft beide Auswahlwerte, bevor es sie ausliest. Prüfe bei Änderungen an dieser Logik auch den Start ohne MQTT-Verbindung.
- Prüfe bei Änderungen an Sitzungen und Workern den Wechsel von Konto oder Spiel-ID sowie das Beenden laufender Streams. Verwende für lokale Tests Testdaten und einen lokalen Broker.
- Die Firmware erwartet eine lokale `secrets.yaml`. Der Adapter liest `/config/secrets.yaml` und verwendet bei aktivem MQTT-TLS standardmäßig `/config/hivemq.pem`. Halte Zugangsdaten und Tokens aus Commits und geteilten Logs heraus.
- Halte Änderungen an der großen Firmware-YAML auf die betroffenen Blöcke beschränkt und behalte deren CRLF-Zeilenenden bei.

## Firmware bauen und Start prüfen

Baue die Firmware im ESPHome Device Builder in Home Assistant. Für eine lokale Prüfung führe die folgenden Befehle mit ESPHome und den benötigten Konfigurationsdateien im Repository-Stamm aus.

```sh
esphome config chessboard.yaml
esphome compile chessboard.yaml
```

Ein erfolgreicher Build bestätigt die Kompilierung. Prüfe nach Änderungen am Startablauf den Kaltstart am ESP32 und die WLAN-Anmeldung anhand des seriellen Logs oder der IP-Adresse im Router.

Übernimm beim Aktualisieren im Device Builder auch die eingebundenen Header `chess_validator.h` und `chessboard_logic.h`. Firmware und Adapter sollten gemeinsam aktualisiert werden. Der Spielabgleich verwendet die bestätigte Zugfolge aus den MQTT-Meldungen `gameFull` und `gameState`.

Ist der ESP32 über WLAN unerreichbar, flashe per USB-C am PC und lies das serielle Log ab dem Reset. Für WLAN-Details kannst du vorübergehend `logger.level` auf `DEBUG` setzen. Beim abgesteckten ESP32 sind Meldungen über fehlende I²C-Bausteine zu erwarten. Wiederholte `abort()`-Meldungen oder Resets zeigen eine Startschleife. Vergleiche bei Bedarf den Start am abgesteckten ESP32 mit dem Start im Schachbrett.

## AppDaemon lokal prüfen

Verwende Python 3.12 in einer virtuellen Umgebung. Die folgenden Befehle installieren die Adapter-Abhängigkeiten und führen die Tests aus. Für die C++-Tests wird ein C++17-Compiler benötigt.

```sh
python3.12 -m venv ../chessboard-adapter-venv
../chessboard-adapter-venv/bin/python -m pip install -r ha_lichess_adapter/requirements.txt
../chessboard-adapter-venv/bin/python -m pip check
../chessboard-adapter-venv/bin/python -B -m unittest discover -s tests -v
g++ -std=c++17 -funsigned-char -Wall -Wextra -I . tests/test_chessboard.cpp -o ../test_chessboard
../test_chessboard
```

Für einen Funktionstest starte AppDaemon mit einem lokalen Broker und Testkonfiguration. Nachdem der Adapter seine MQTT-Themen abonniert hat, publiziere `offline` auf `chessboard/status` und prüfe, ob der Adapter `Chessboard is offline in LichessApiHandler` protokolliert. Verwende `PYTHONDONTWRITEBYTECODE=1` für lokale Python-Prüfungen im Checkout, damit vorhandene Bytecode-Dateien bei Imports erhalten bleiben.
