# Technische Dokumentation

[Zur Projektübersicht und Installation](../README.md)

## Inhaltsverzeichnis

- [Systemaufbau](#systemaufbau)
- [Gerätestart und Sensorerfassung](#gerätestart-und-sensorerfassung)
- [Gemeinsamer Stellungszustand](#gemeinsamer-stellungszustand)
- [Lokaler Spielablauf](#lokaler-spielablauf)
- [Online-Spiel mit Lichess](#online-spiel-mit-lichess)
- [AppDaemon-Adapter](#appdaemon-adapter)
- [MQTT-Schnittstelle](#mqtt-schnittstelle)
- [Tests und Fehlersuche](#tests-und-fehlersuche)

## Systemaufbau

Das Brett hat zwei Betriebsarten. Bei einer lokalen Partie verarbeitet der ESP32 die Züge und die Spielzeit. Bei einer Online-Partie übernimmt Lichess die Spielleitung. Das Brett führt eine eigene bestätigte Stellung für die physisch ausgeführten Züge und gleicht sie mit der Zugliste von Lichess ab.

```mermaid
flowchart LR
    Hardware["Hall-Sensoren und Uhrtasten"] --> FW["ESP32 und ESPHome"]
    FW --> Display["OLEDs, LEDs und Summer"]
    FW --> Web["ESPHome-Weboberfläche und native API"]
    FW <-->|"MQTT"| Broker["MQTT-Broker"]
    Broker <-->|"MQTT"| Adapter["AppDaemon mit LichessApiHandler"]
    Adapter <-->|"Board API und Ereignisstreams"| Lichess["Lichess"]
```

Der ESPHome Device Builder in Home Assistant dient zum Konfigurieren, Kompilieren, Flashen und Lesen der Gerätelogs. AppDaemon läuft als eigener Dienst. Seine Worker halten die Online-Verbindungen offen und führen Lichess-Kommandos aus. Der ESP32 stellt über Port `80` seine Weboberfläche bereit. [Firmware](../chessboard.yaml) · [AppDaemon-Einstiegspunkt](../ha_lichess_adapter/LichessApiHandler.py)

## Gerätestart und Sensorerfassung

### Start und Grundstellung

Die Firmware startet auf `esp32dev` mit ESP-IDF. `reset_current_game_values` setzt Modell, PGN, Spielzustände, Online-Abgleich und Uhren zurück. Weitere Startaktionen bereiten die Anzeigen und die Kontenauswahl vor. `update_lichess_token` wartet auf die Initialwerte beider ESPHome-Selektoren, weil ihre Rückrufe einzeln ausgelöst werden können. Beim MQTT-Verbindungsaufbau veröffentlicht die Firmware die Kontoinformationen erneut und fordert den Spielstand an.

Im Leerlauf prüft `initial_position_state_update` die Grundstellung anhand der Belegung. Die beiden Startreihen jeder Farbe müssen belegt sein und alle mittleren Felder leer. Die korrekten Figurentypen auf den Startfeldern ergeben sich aus der tatsächlichen Aufstellung durch die Spieler. Erkennt die Firmware bei einer lokalen Partie wieder eine vollständige Grundstellung, prüft `reset_at_initial_position` sie nach zwei Sekunden erneut, bevor das Brett bei weiterhin inaktivem Spiel die Werte für eine neue Partie zurücksetzt. [Start- und Rücksetzlogik](../chessboard.yaml)

### Hardware laut Firmware-Konfiguration

| Komponente | Anschluss oder Adresse | Funktion |
| --- | --- | --- |
| Analoge Multiplexer | Auswahlsignale `GPIO14`, `GPIO25`, `GPIO26`, `GPIO27` | Wählen einen von 16 Kanälen. Pro Kanal liest die Firmware vier analoge Werte. |
| ADC | `GPIO34`, `GPIO35`, `GPIO36`, `GPIO39` | Erfassen die Hall-Spannungen. |
| I²C-Hauptbus | SDA `GPIO21`, SCL `GPIO22`, `200 kHz` | Verbindet die I²C-Multiplexer und den weißen GPIO-Expander. |
| Schwarzer TCA9548A | `0x70` | Kanal `7` führt zum schwarzen OLED und Kanal `2` zum schwarzen PCF8574. |
| Weißer TCA9548A | `0x77` | Kanal `7` führt zum weißen OLED. |
| Zwei SSD1306-OLEDs | Je `0x3C` hinter dem jeweiligen I²C-Multiplexer | Zeigen Uhr, Menü und Meldungen. |
| PCF8574-Expander | Schwarz `0x20` hinter Kanal `2`, Weiß `0x27` direkt am Hauptbus | Lesen Tasten und schalten die Status-LEDs. |
| Summer | `GPIO4` | Signalisiert unter anderem Zugaufforderungen, Meldungen und Partieende. |

### Von der Spannung zur Belegung

1. `update_all_hall_sensors` durchläuft die 16 Multiplexer-Stellungen. Nach jedem Umschalten wartet die Firmware standardmäßig `2 ms` und liest die vier ADC-Kanäle mit je `40` Samples.
2. `hall_sensor_order` ordnet die Hardware-Reihenfolge den 64 Feldern des Schachmodells zu. `voltage_field_offset` korrigiert den Nullpunkt pro Feld und `voltage_field_drift` berücksichtigt die aktuelle gemeinsame Drift.
3. `update_raw_position_current` vergleicht den Betrag der korrigierten Spannung mit dem feldspezifischen Schwellwert. Aus Betrag und Vorzeichen entsteht `raw_position_current` mit `+1` für Weiß, `-1` für Schwarz und `0` für leer. Die geschätzte Drift aktualisiert sich aus den Feldern, die der Durchlauf als leer erkennt.
4. Der Leerlauf erfasst die Felder standardmäßig alle `500 ms`. Während einer laufenden Partie startet `main_loop` standardmäßig alle `300 ms`. Steht bereits eine Zugübernahme an, verwenden die Messskripte die zuletzt vollständig erfasste Belegung. Die Diagnose sammelt unter anderem Mess- und Berechnungsdauer sowie Grenzwerte zwischen belegten und freien Feldern.

Das Modell zählt von `a8` mit Index `0` zeilenweise bis `h1` mit Index `63`. Die Hall-Werte liefern Belegung und Farbe. Die Figurentypen kommen beim Start aus der Grundstellung und werden danach aus den erkannten Zügen fortgeschrieben. [Sensor-Konfiguration und Messskripte](../chessboard.yaml)

## Gemeinsamer Stellungszustand

| Wert | Inhalt und Lebensdauer |
| --- | --- |
| `raw_position_current` | Letzte vollständig erfasste Belegung des physischen Bretts. |
| `game_position().committed` | Bestätigte Stellung als `chess_validator::TableState`. Enthält die 64 Figurentypen samt Farben, die Zugfarbe, vier Rochaderechte, das En-passant-Zielfeld, den Halbzugzähler und die Vollzugnummer. |
| `game_position().preview` | Optionaler `BoardMove` mit möglicher Folgestellung, UCI-Zug, PGN-Text und einem gegebenenfalls erkannten Ergebnis. Verschwindet bei der Übernahme, beim Zurückstellen oder wenn das Messbild keine gültige Vorschau mehr ergibt. |
| `fen_position_history` | Schlüssel bereits übernommener lokaler Stellungen für den Wiederholungsvergleich. |
| `lichess_server_moves` und `lichess_played_moves` | Vollständige bestätigte Server-Zugfolge und auf dem physischen Brett bereits übernommene Online-Züge. |

`TableState` ist das gemeinsame Stellungsmodell für Firmware und Validator. `apply_move` setzt die Figuren um und aktualisiert im selben Schritt das Zugrecht und die Zusatzfelder. Die FEN-Ausgabe serialisiert direkt die bestätigte Stellung. Die lokale Web-Brettansicht und die Anzeige des letzten PGN-Zugs können vor der Übernahme eine Vorschau zeigen. Die PGN-Historie wächst bei der Übernahme. [Stellungsmodell](../chess_validator.h) · [Firmware-Hilfslogik](../chessboard_logic.h)

### Erkennung und Regelprüfung

`compare_board` vergleicht die bestätigte Figurenfarbe pro Feld mit der gemessenen Belegung. `prepare_board_move` leitet daraus einen Kandidaten für Start und Ziel ab und wendet ihn auf eine Kopie der Stellung an. Die Belegung der berechneten Folgestellung muss über alle 64 Felder mit dem Messbild übereinstimmen. Bei eingeschalteter Zugprüfung oder bei einem erwarteten Lichess-Zug prüft `is_move_invalid` zusätzlich Zugrichtung, Hindernisse und Königssicherheit. Aus der gleichen Folgestellung berechnet die Firmware Schach, Matt und die unterstützten automatischen Remisfälle.

| Zugform | Was die Firmware erwartet |
| --- | --- |
| Einfacher Zug | Die am Zug befindliche Farbe verschwindet vom Startfeld und erscheint am Zielfeld. |
| Schlagzug | Das Zielfeld wechselt zur Farbe des ziehenden Spielers. Die Figur am Startfeld verschwindet. |
| Rochade | König und Turm erreichen beide ihre Zielfelder. Bei aktiver Regelprüfung gelten zusätzlich Rochaderechte und die Regeln für freie und sichere Königsfelder. |
| En passant | Der eigene Bauer erreicht das En-passant-Zielfeld, und der gegnerische Bauer verschwindet vom angrenzenden Feld. |
| Umwandlung | Die Belegung zeigt den Bauernzug zur letzten Reihe. Der Figurentyp kommt aus der Einstellung `Promotion to` oder aus dem Suffix eines erwarteten Lichess-Zugs wie `a7a8n`. |

Während eine Figur in der Hand ist, ergibt das Messbild in der Regel noch keinen vollständigen Zug. Blau signalisiert im laufenden Spiel die Zugfarbe, Grün einen erkannten gültigen Zug und Rot eine Abweichung ohne gültigen Kandidaten. Das OLED kann für einen regelwidrigen Zug zusätzlich einen Grund anzeigen. Die Option `Move validator` erlaubt im lokalen Betrieb auch einfache, physisch nachvollziehbare freie Züge. Für einen erwarteten Lichess-Zug bleibt die Regelprüfung aktiv. [Zugerkennung und Sonderzüge](../chessboard_logic.h) · [LED- und OLED-Skripte](../chessboard.yaml)

### Beispiel für FEN, UCI und PGN

Beim ersten Zug `e2e4` meldet der Sensor `e2` als leer und `e4` als weiß belegt. Der Validator kennt aus der Grundstellung den weißen Bauern auf `e2`. `e2e4` ist die UCI-Schreibweise für den Zug zwischen den beiden Koordinaten. Der Zugtext für die PGN-Historie lautet `e4`. Nach der Übernahme ergibt sich die folgende FEN.

```text
rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 1
```

Schwarz ist am Zug und alle vier Rochaderechte gelten weiter. `e3` ist das überquerte Feld des Bauerndoppelschritts. Der Halbzugzähler steht nach dem Bauernzug auf `0` und die Vollzugnummer bis zum ersten schwarzen Zug auf `1`. Der Wiederholungsschlüssel berücksichtigt das En-passant-Feld nur, wenn aus der Stellung tatsächlich ein legaler En-passant-Schlag möglich ist. Damit können sich die FEN und der Wiederholungsschlüssel beim En-passant-Feld unterscheiden. [Zugübernahme und FEN](../chess_validator.h) · [Wiederholungsschlüssel](../chessboard_logic.h)

## Lokaler Spielablauf

1. Sobald die gemessene Grundstellung zur bestätigten Ausgangsstellung passt, startet eine der Uhrtasten eine lokale Partie. Weiß erhält das erste Zugrecht.
2. `main_loop` vergleicht das zuletzt vollständige Messbild mit der bestätigten Stellung und gegebenenfalls mit der Vorschau. Die Rückkehr zur bestätigten Belegung verwirft die Vorschau. Bei einer neuen Belegung erzeugt `move_validator` gegebenenfalls eine neue Vorschau.
3. Die Uhrtaste der ziehenden Seite setzt bei vorhandener Vorschau `move_to_store_flag`. `store_move` verrechnet zunächst die bisherige Bedenkzeit der ziehenden Seite. Läuft ihre Zeit dabei ab, beendet die Firmware die Partie vor der Zugübernahme.
4. Bei einer Übernahme ersetzt die Folgestellung die bestätigte Stellung. Zugtext, FEN, Brettanzeige und Wiederholungshistorie aktualisieren sich. Bei einem fortgesetzten Spiel erhält die Seite, die gerade gezogen hat, den eingestellten Zeitaufschlag. Der nächste Zeittakt belastet die nun am Zug befindliche Seite.
5. `Set` öffnet während einer lokalen Partie das Menü, rechnet die bis dahin verbrauchte Zeit ab und leert die Vorschau beim Pausieren. `Back` setzt die Partie und die Zeitmessung fort.

Die Uhren speichern Millisekunden. `settle_clock` zieht die seit der letzten Abrechnung verstrichene Zeit ab und begrenzt die Restzeit auf mindestens null. Ein eigener Ein-Sekunden-Takt aktualisiert die Anzeigen. Die Anzeige rundet angefangene Sekunden auf. [Uhrfunktionen](../chessboard_logic.h) · [Spielskripte](../chessboard.yaml)

### Partieende und Export

`inform_game_over` stoppt die Partie, setzt Ergebnisanzeige und LEDs, räumt die Vorschau auf und aktualisiert die PGN-Ausgabe. Die Zugprüfung erkennt Matt, Patt, bestimmte Fälle unzureichenden Materials und die 75-Züge-Regel mit 150 Halbzügen ohne Bauernzug oder Schlag. Die lokale Wiederholungshistorie ermöglicht die Remisreklamation ab dem dritten Auftreten der aktuellen Stellung und ein automatisches Remis ab dem fünften Auftreten. Bauernzüge und Schläge beginnen einen neuen Abschnitt der Historie.

`create_full_pgn` ergänzt die Zugliste um Kopfzeilen mit Zeitkontrolle, Zeitangaben und Ergebnis. Die Firmware stellt die PGN-Historie in Teilen über Textsensoren bereit und kann die vollständige PGN per Telegram senden. Der automatische Versand am Ende gilt für lokale Partien mit mindestens einem übernommenen Zug. Der Webserver bietet zusätzlich eine manuelle Aktion. [Partieende und Export](../chessboard.yaml) · [Remisprüfung](../chess_validator.h)

## Online-Spiel mit Lichess

### Partie starten

`New Lichess Game` prüft die Grundstellung und die MQTT-Verbindung. `lichess_create_new_game` schickt einen `createGame`-Aufruf mit Zeitkontrolle, Gegnerauswahl, Farbe und Wertung. Der Adapter unterscheidet je nach Einstellung eine direkte Herausforderung, ein KI-Spiel und die Spielersuche. Die Antwort `createdGameId` meldet das Ergebnis der Anfrage. Bei einer direkten Herausforderung kann ihre ID zunächst eine ausstehende Challenge bezeichnen. `gameStart` liefert die Spiel-ID und Spielerfarbe für die eigentliche Partie.

Beim Start setzt die Firmware den physischen Spielzustand auf die Grundstellung zurück, teilt dem Adapter die Spiel-ID mit und wartet auf die bestätigte Zugfolge. `gameFull` enthält den vollständigen Spielstand, `gameState` die folgenden Aktualisierungen. Beide Meldungen transportieren eine vollständige Zugliste. Die Firmware übernimmt die Serverzeiten daraus. Die lokale Anzeige kann nach den ersten beiden Halbzügen anhand der Länge der Serverliste bestimmen, welche Uhr zwischen zwei Aktualisierungen weiterläuft. [Online-Skripte der Firmware](../chessboard.yaml) · [Lichess-Aufrufe](../ha_lichess_adapter/lichess_helpers.py)

Eingehende Herausforderungen für Standardschach zeigt das Brett im Leerlauf an. Über `Accept challenge` nimmt der Spieler die angezeigte Herausforderung bei gesetzter Grundstellung an. Für eine Arena gleicht der Adapter Name, Turnierstatus und Zeitkontrolle mit den offiziellen Lichess-Turnieren ab. Nach erfolgreicher Anmeldung speichert die Firmware die Turnier-ID für die Wiederanmeldung. Die Arena-Zuordnung bleibt von der ID der jeweils laufenden Partie getrennt. Auch ein Arena-Spiel startet für das Brett mit `gameStart`. [Menü und Ereignisverarbeitung](../chessboard.yaml) · [Arena-Auswahl](../ha_lichess_adapter/lichess_helpers.py)

### Eigener Zug am Brett

1. Die Sensoren und der Validator erkennen eine Vorschau. Die Uhrtaste stößt `store_move` an. Ist die Zugfolge auf dem Brett bereits auf dem Serverstand, ruft das Skript `lichess_make_move` auf.
2. Die Firmware sendet `makeMove` mit UCI-Zug, Spiel-ID und `request_id`. Im Modus mit einer zweiten berechtigten Person am Brett verwendet sie für deren Zug `makeMoveOpponent` und der Adapter den zweiten Kontozugang.
3. Der Zug bleibt ausstehend und die Firmware wertet währenddessen keine weiteren Spielzüge aus. `moveResult` meldet das Ergebnis des API-Aufrufs. Die Übernahme ins Stellungsmodell erfolgt, sobald `gameState` oder `gameFull` genau den ausstehenden Zug an der nächsten Position der bestätigten Zugliste enthält.
4. `store_move` übernimmt dann die berechnete Folgestellung und ergänzt `lichess_played_moves`. Die Zeitwerte kommen aus den Lichess-Updates, einschließlich des serverseitig angewandten Inkrements.

```mermaid
sequenceDiagram
    participant F as ESPHome
    participant M as MQTT-Broker
    participant A as AppDaemon
    participant L as Lichess
    F->>F: Vorschau erkennen und Uhrtaste auswerten
    F->>M: api_call mit UCI-Zug und request_id
    M->>A: API-Aufruf zustellen
    A->>L: Zug über Board API einreichen
    par Antwort auf den API-Aufruf
        A-->>M: moveResult
        M-->>F: Ergebnis des API-Aufrufs
    and Bestätigte Zugfolge
        L-->>A: gameState oder gameFull
        A-->>M: Normierte Zugliste und Uhrzeiten
        M-->>F: Spielstand
    end
    F->>F: Vorschau bei passendem nächsten Serverzug übernehmen
```

Die Antwort des API-Aufrufs und der Board-Stream können in unterschiedlicher Reihenfolge eintreffen. Der Abgleich verwendet für die Übernahme die Zugfolge und für die Fehlerantwort die Spiel-ID und `request_id`. [Zugübermittlung und Abgleich](../chessboard.yaml) · [API-Worker](../ha_lichess_adapter/lichess_components.py)

### Gegnerzug und Wiederherstellung

Ist die Serverliste länger als die auf dem Brett übernommene Liste, zeigt `lichess_show_next_move` den nächsten UCI-Zug mit `Play on board` an. Sobald die gemessene Belegung genau zu diesem Zug passt, übernimmt `store_move` ihn automatisch. Das gilt auch beim Nachspielen mehrerer Serverzüge nach dem Wiederverbinden. Diese Züge stehen bereits in der Serverliste.

| Situation | Verhalten der Firmware |
| --- | --- |
| MQTT-Verbindung unterbrochen | Die Firmware setzt `lichess_snapshot_ready` zurück und wartet für weitere Online-Züge auf einen Spielstand. Beim Wiederverbinden fordert sie einen neuen Stand an. |
| Ausstehender Zug ohne Bestätigung | Nach mindestens 15 Sekunden fordert der im Drei-Sekunden-Takt laufende Abgleich mit `refresh: true` einen neuen vollständigen Stand an. Ein `moveResult` mit `unknown` stößt diese Prüfung beim nächsten Intervall an. |
| Abgelehnter Zug oder abweichender nächster Serverzug | Die Firmware verwirft die Vorschau und zeigt `Move not confirmed` und `Restore last position`. Der Spieler stellt die letzte bestätigte Belegung wieder her. Auch ein angeforderter vollständiger Prüfstand ohne den ausstehenden Zug kann diese Wiederherstellung auslösen. |
| Serverliste und Brettliste haben sich auseinanderentwickelt | Wenn die Brettliste kein Präfix der aktiven Serverliste mehr ist, stoppt die Firmware die lokale Zugerfassung und fordert die Grundstellung an. Dort setzt sie die Brettliste zurück und gibt die bestätigten Serverzüge nacheinander zum Nachspielen vor. Das kann etwa nach einer bestätigten Zugrücknahme auftreten. |
| Lichess meldet das Partieende | Die Firmware verarbeitet einen eventuell noch ausstehenden bestätigten Zug aus dem terminalen Spielstand und schließt anschließend die Partie ab. Ein kontoweites `gameFinish` dient mit zwei Sekunden Verzögerung als Ersatz, damit der Board-Stream den letzten Zug noch bestätigen kann. |

Der Stellungsabgleich beginnt mit der üblichen Grundstellung und arbeitet mit einer Folge von UCI-Zügen. Der Lichess-Kontostream filtert beim Einsteigen bereits laufende Spiele mit vorhandenem letztem Zug aus. Der beschriebene Wiederverbindungsablauf bezieht sich auf eine Online-Partie, deren Spiel-ID das laufende Gerät kennt. [Wiederherstellung im ESP32](../chessboard.yaml) · [Filter im Kontostream](../ha_lichess_adapter/lichess_helpers.py)

## AppDaemon-Adapter

`LichessApiHandler` registriert beim Start alle MQTT-Handler, bevor der Netzwerk-Loop startet. Beim Verbinden sendet der Adapter `adapterReady`. Er kann Status, Token-Aktualisierungen und Spiel-ID in unterschiedlicher Reihenfolge empfangen. `_start_ready_workers` aktiviert die passenden Worker, sobald das Brett online ist und der jeweilige Worker die nötige Sitzung und gegebenenfalls eine gültige Spiel-ID hat.

| Baustein | Technische Aufgabe |
| --- | --- |
| `MqttGateway` | Verbindet sich über Paho mit dem Broker, registriert Topics und verteilt Nachrichten an Handler. Bereits gespeicherte MQTT-Kommandos auf `api_call` werden beim Abonnieren übersprungen. |
| `LichessClientPool` | Verwaltet getrennte Lichess-Sitzungen für API-Aufrufe und Board-Streams der beteiligten Konten. Bei einem Kontowechsel schließt der Adapter die betroffenen Sitzungen. |
| `LichessWorkerEvent` | Liest den Kontostream des Hauptkontos und liefert unter anderem passende Spielstarts, Partiebeendigungen und eingehende Herausforderungen. |
| `LichessWorkerBoard` | Liest den Spielstream für eine aktive Spiel-ID. Der Hauptworker publiziert die aufbereiteten Spielstände. Der zweite Worker kann bei einem zweiten Konto einen eigenen Spielstream offen halten. |
| `LichessWorkerApi` | Reiht Kommandos in eine Warteschlange ein und verarbeitet sie pro Worker-Lauf nacheinander. Jeder Eintrag hält die zugehörigen Kontositzungen, die Spiel-ID und bei Spielaufrufen deren Generation fest. So wird ein noch wartender Zug nach einem Spiel- oder Sitzungswechsel anhand seines ursprünglichen Kontexts geprüft. |

Der Board- und der Kontostream unternehmen nach einer Unterbrechung Wiederverbindungsversuche mit drei Sekunden Abstand. Wechsel von Spiel-ID oder Konto stoppen betroffene Streams. Bei `offline` oder MQTT-Trennung räumt die Koordination ihren aktuellen Brettzustand auf, stoppt Worker und schließt Sitzungen. [Adapter-Koordination](../ha_lichess_adapter/LichessApiHandler.py) · [Worker und MQTT](../ha_lichess_adapter/lichess_components.py)

## MQTT-Schnittstelle

Alle Topics liegen unter `chessboard/`. ESPHome empfängt Antworten über einen MQTT-Textsensor, hängt sie an `lichess_queue` an und verarbeitet sie in Reihenfolge in `lichess_drain_queue` und `lichess_handle_response`.

| Topic | Richtung | Nutzdaten |
| --- | --- | --- |
| `chessboard/status` | Brett → Adapter | ESPHome-Gerätestatus `online` oder `offline` |
| `chessboard/token_main` | Brett → Adapter | Aktualisierung des Hauptkontos mit den Feldern `token` und `user_id` |
| `chessboard/token_opponent` | Brett → Adapter | Entsprechende Aktualisierung für das optionale zweite Konto |
| `chessboard/game_id` | Brett → Adapter | `game_id` oder `idle` als Leerlaufwert. Das optionale Feld `refresh: true` startet den Haupt-Board-Stream für einen frischen Spielstand neu. |
| `chessboard/api_call` | Brett → Adapter | `type`, `request_id` und befehlsspezifische Felder. Spielgebundene Befehle verwenden `game_id`. Zugbefehle senden zusätzlich `move` in UCI-Notation. |
| `chessboard/response` | Adapter → Brett | `adapterReady`, Konto- und Challenge-Ereignisse, Antworten auf API-Aufrufe und bestätigte Spielstände |

Beispiel für einen Zugauftrag mit fiktiver Spiel-ID und Anfragekennung.

```json
{"type": "makeMove", "game_id": "abcd1234", "move": "e2e4", "request_id": "example-request"}
```

Der Adapter unterscheidet bei `moveResult` zwischen `success`, `failed` und `unknown`. Eine HTTP-Ablehnung im 4xx-Bereich ergibt `failed`. Bei einem Transportfehler oder Serverfehler kann die Verarbeitung auf dem Server offen sein, weshalb der Adapter `unknown` meldet und die Firmware den vollständigen Spielstand erneut anfordert.

`reduce_response_board` bildet Lichess-`gameFull` und `gameState` auf dieselben Kernfelder ab. `gameFull` enthält die Zustandsdaten bei Lichess in einem verschachtelten Objekt. In beiden MQTT-Varianten steht die Spiel-ID in `id`, der Status in `state` und die vollständige Zugfolge als durch Leerzeichen getrennte UCI-Züge in `moves`. `wtime_ms` und `btime_ms` geben verfügbare Uhrzeiten in Millisekunden an. `win` gibt gegebenenfalls `w` oder `b` an. Hinzu kommen Kennzeichen für Remisangebote und Zugrücknahmen.

Beispiel für den aufbereiteten Spielstand nach dem ersten Zug in einer 15+10-Partie.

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

Die Firmware prüft beim Empfang von Spielständen Spiel-ID und UCI-Format. Die Vollständigkeit der Liste ermöglicht den Präfixvergleich und die Zuordnung eines ausstehenden Zugs. [Firmware-MQTT-Skripte](../chessboard.yaml) · [Nachrichtenaufbereitung](../ha_lichess_adapter/lichess_helpers.py) · [MQTT-Topics im Adapter](../ha_lichess_adapter/LichessApiHandler.py)

## Tests und Fehlersuche

### Automatisierte Abdeckung

| Testdatei | Was sie prüft |
| --- | --- |
| [test_chessboard.cpp](../tests/test_chessboard.cpp) | Sensorbelegung und Zugvorschau, Sonderzüge, FEN-Zähler, Matt und Remis, Wiederholung, Uhrfunktionen und Präfixvergleich. |
| [test_firmware_flow.py](../tests/test_firmware_flow.py) | Kompiliert `main_loop` und `store_move` aus der YAML mit Testimplementierungen der ESPHome-Komponenten. Prüft unter anderem die Vorschau vor der Übernahme, die Zeitaufschläge und die Übernahme nach passender Online-Bestätigung. |
| [test_adapter.py](../tests/test_adapter.py) | Prüft Datenreduktion, Aufrufvarianten, Fehlerantworten, verschiedene MQTT-Startreihenfolgen, gespeicherte Kommandos und Worker-Wechsel. |

Die Befehle stehen in der [Projektübersicht](../README.md#projekt-lokal-prüfen). Der ESPHome-Build prüft zusätzlich die Zusammensetzung der YAML und der C++-Header für den ESP32. Die reale Abtastung und die Reaktion von OLEDs, Tasten, LEDs und Netzwerk zeigen sich am Gerät.

### Fehler nach Schicht eingrenzen

| Symptom | Prüfung |
| --- | --- |
| ESP32 erscheint nach dem Flashen nicht im WLAN | Öffne das serielle Log ab Reset über USB. Prüfe, ob der Bootloader die App lädt, ob ein `abort()` oder wiederholte Resets auftreten und ob das Log die WLAN-Anmeldung erreicht. Eine im Router vergebene IP zeigt die WLAN-Anmeldung. Der Standard-Loglevel ist `ERROR`. `DEBUG` liefert bei einer Diagnose zusätzliche Informationen. |
| I²C-Fehler beim Start | Beim einzeln am PC angeschlossenen ESP32 fehlen die externen I²C-Geräte. Prüfe das serielle Verhalten zusätzlich mit angeschlossenem Brett und vergleiche die fehlerhaften Adressen mit der Hardwaretabelle. Bei einem Fehler am bestückten Brett sind Versorgung, SDA/SCL, Steckverbindungen und die Zuordnung hinter den Multiplexern die nächsten Anhaltspunkte. |
| Grundstellung wird nicht erkannt oder ein Feld reagiert falsch | Prüfe Farbe und Belegung des Felds sowie freie Felder in der Brettmitte. Die relevanten Firmware-Stellen sind `hall_sensor_order`, `voltage_field_offset`, `voltage_field_detection_threshold` und die Diagnose des Felds mit der größten Abweichung. |
| LEDs zeigen einen Zugfehler | Bringe das Brett auf die letzte bestätigte Belegung zurück und führe den Zug vollständig aus. Bei Rochade müssen König und Turm auf ihren Zielfeldern stehen. Bei en passant muss der geschlagene Bauer entfernt sein. Bei einem Regelfehler kann das OLED den Grund anzeigen. |
| Lokales Spiel läuft, Lichess bleibt unerreichbar | Prüfe MQTT-Verbindung und TLS-Einstellungen beider Clients, dann `adapterReady`, Gerätestatus, Spiel-ID und den Eingang von `gameFull` oder `gameState`. Ein aktiver MQTT-Client allein bestätigt noch keinen nutzbaren Lichess-Spielstream. |
| Online-Zug bleibt ausstehend | Vergleiche Spiel-ID und `request_id` im `moveResult` sowie den nächsten UCI-Eintrag der Serverliste. Folge bei `Restore last position` der Rücksetzaufforderung. Bei `Set initial position` folgt nach der Grundstellung das Nachspielen der bestätigten Zugfolge. |

Für einen Test des Status-Handlers kann in einer isolierten Testumgebung nach dem Start des Adapters `offline` auf `chessboard/status` veröffentlicht werden. Der erwartete Logeintrag lautet `Chessboard is offline in LichessApiHandler`. In einem laufenden Spiel löst dieselbe Nachricht die Bereinigung der Sitzungen aus. [Arbeitsanweisungen und lokaler Funktionstest](../AGENTS.md)
