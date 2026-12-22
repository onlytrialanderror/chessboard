# Elektronisches Schachbrett

Das Projekt betreibt ein physisches Schachbrett auf einem ESP32 mit ESPHome. Hall-Sensoren erfassen die Belegung der 64 Felder. Die Firmware erkennt daraus Züge, prüft sie nach den Regeln des Standardschachs und steuert Schachuhren, OLED-Anzeigen und LEDs. Lokale Partien verarbeitet der ESP32 selbst. Für Online-Partien verbindet ein AppDaemon-Adapter das Brett über MQTT mit Lichess.

Die [technische Dokumentation](docs/architektur.md) beschreibt den Weg vom Hall-Sensor bis zur bestätigten Stellung, den Ablauf einer lokalen Partie, den Lichess-Abgleich und die Fehlersuche.

## Dateien im Projekt

| Datei | Aufgabe |
| --- | --- |
| [chessboard.yaml](chessboard.yaml) | ESPHome-Konfiguration, Hardwareanbindung, Bedienung und Spielabläufe |
| [chess_validator.h](chess_validator.h) | Stellungsmodell, FEN, Zugregeln und Anwendung von Zügen |
| [chessboard_logic.h](chessboard_logic.h) | Gemeinsamer Spielzustand, Zuordnung der Sensorbelegung zu Zügen, Uhr- und Lichess-Hilfsfunktionen |
| [ha_lichess_adapter/apps.yaml](ha_lichess_adapter/apps.yaml) | Registrierung des Lichess-Adapters in AppDaemon |
| [LichessApiHandler.py](ha_lichess_adapter/LichessApiHandler.py) | Koordination von MQTT-Status, Konten, Sitzungen und Workern |
| [lichess_components.py](ha_lichess_adapter/lichess_components.py) | MQTT-Client, Lichess-Sitzungen, Datenströme und Warteschlange für API-Aufrufe |
| [lichess_helpers.py](ha_lichess_adapter/lichess_helpers.py) | Lichess-Aufrufe und Umsetzung der Antworten in das MQTT-Format des Bretts |
| [tests/](tests/) | Automatisierte Tests für Schachlogik, Firmware-Ablauf und Adapter |

## Firmware einrichten

1. Lege im Konfigurationsverzeichnis des ESPHome Device Builders die drei Dateien `chessboard.yaml`, `chess_validator.h` und `chessboard_logic.h` nebeneinander ab.
2. Trage die in `chessboard.yaml` referenzierten `!secret`-Werte in der dortigen `secrets.yaml` ein. Die folgende Tabelle nennt die Gruppen und ihre Schlüsselnamen. ESPHome benötigt beim Validieren auch die Werte für Funktionen, die im Spielbetrieb optional sind.
3. Validiere und installiere `chessboard.yaml` über den ESPHome Device Builder. Verwende für die Erstinstallation oder bei einem unerreichbaren Gerät eine serielle USB-Verbindung. Nach erfolgreicher WLAN-Anmeldung und mit funktionierendem ESPHome-OTA kann der Device Builder weitere Versionen drahtlos installieren.

| Konfiguration | Schlüssel der ESPHome-Konfiguration |
| --- | --- |
| WLAN | `wifi_ssid`, `wifi_password` |
| MQTT | `mqtt_broker`, `mqtt_port`, `mqtt_user`, `mqtt_password` |
| Lichess-Konten | `chessboard_player_a` bis `chessboard_player_d`, `chessboard_token_a` bis `chessboard_token_d`, `chessboard_secret_key` |
| Gegner und Menüvorgaben | `chessboard_opponent_a` bis `chessboard_opponent_g`, `chessboard_preset_a` bis `chessboard_preset_c` |
| Telegram-PGN-Export | `telegram_cheesboard_url`, `telegram_cheesboard_chat_id_a`, `telegram_cheesboard_chat_id_b` |

Die Telegram-Schlüssel sind im Code mit `cheesboard` geschrieben. Zugangsdaten, Tokens und die lokale `secrets.yaml` gehören in die jeweilige Zielumgebung.

Nach dem Start zeigt der ESPHome-Webserver am Gerät unter anderem Spielparameter, Brettgrafik, PGN, FEN, Uhrzeiten und Lichess-Status. Für eine lokale Partie stelle beide Farben in die Grundstellung und drücke eine der beiden Uhrtasten. Weiß beginnt.

## AppDaemon für Lichess einrichten

1. Übernimm die drei Python-Dateien aus [ha_lichess_adapter/](ha_lichess_adapter/) in das App-Verzeichnis von AppDaemon und registriere die App mit dem Eintrag aus [apps.yaml](ha_lichess_adapter/apps.yaml).
2. Stelle die in [requirements.txt](ha_lichess_adapter/requirements.txt) aufgeführten Python-Abhängigkeiten in der AppDaemon-Laufzeit bereit.
3. Hinterlege in der für AppDaemon sichtbaren `/config/secrets.yaml` denselben `chessboard_secret_key` wie auf dem Brett. Lege dort zusätzlich die verschachtelte Gruppe `mqtt` mit `host`, `port`, `username`, `password` und bei Bedarf `client_id` an. Für den Broker mit TLS setzt der Adapter `mqtt_tls: true` und liest die CA-Datei standardmäßig aus `/config/hivemq.pem`. Der Schlüssel `mqtt_ca_cert` legt bei Bedarf einen anderen Pfad fest.
4. Verbinde Firmware und Adapter mit demselben MQTT-Broker. Die aktuelle Firmware-Konfiguration aktiviert MQTT-TLS und Zertifikatsprüfung. Firmware und Adapter haben jeweils eigene MQTT-Einstellungen.

## Projekt lokal prüfen

Die Firmware erwartet die oben genannten lokalen Konfigurationswerte. Als Alternative zum Build im ESPHome Device Builder kannst du im Repository-Stamm beide Befehle ausführen.

```sh
esphome config chessboard.yaml
esphome compile chessboard.yaml
```

Die folgenden Hosttests benötigen Python 3.12 und einen C++17-Compiler. Die virtuelle Umgebung und die C++-Testdatei liegen neben dem Repository.

```sh
python3.12 -m venv ../chessboard-adapter-venv
../chessboard-adapter-venv/bin/python -m pip install -r ha_lichess_adapter/requirements.txt
../chessboard-adapter-venv/bin/python -B -m unittest discover -s tests -v
g++ -std=c++17 -funsigned-char -Wall -Wextra -I . tests/test_chessboard.cpp -o ../test_chessboard
../test_chessboard
```

Die Hosttests prüfen die Schachlogik, ausgewählte Firmware-Lambdas und das Verhalten des Adapters mit Testdaten. Am physischen Brett lassen sich zusätzlich Start, WLAN, Feldzuordnung, Anzeigen, Tasten und das Zusammenspiel mit einem laufenden Broker prüfen.

## Lizenz

Das Repository enthält den Text der [GNU General Public License Version 3](LICENSE).
