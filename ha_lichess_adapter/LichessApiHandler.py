"""AppDaemon integration for a physical chessboard talking to Lichess via MQTT.

This module wires together:
- MQTT topic subscriptions/publishing (via :class:`lichess_components.MqttGateway`)
- Lichess API / event / board streaming workers (via the worker classes in ``lichess_components``)
- Token handling (tokens are received via MQTT encrypted payloads)

No business logic should live on the MQTT callbacks beyond:
- decrypt / validate inputs
- update state
- start/stop the appropriate worker threads and sessions
"""

import appdaemon.plugins.hass.hassapi as hass
import json

import lichess_helpers as lh
from lichess_components import (
    LichessClientPool,
    LichessWorkerApi,
    LichessWorkerBoard,
    LichessWorkerEvent,
    MqttGateway,
)

# ---------------------------------------------------------------------------
# Constants / defaults
# ---------------------------------------------------------------------------

IDLE_GAME_ID = "idle"
IDLE_LICHESS_TOKEN = "idle"

STATUS_OFFLINE = "offline"
STATUS_ONLINE = "online"

# MQTT topics
MQTT_API_CALL_TOPIC = "chessboard/api_call"
MQTT_GAME_ID_TOPIC = "chessboard/game_id"
MQTT_TOKEN_MAIN_TOPIC = "chessboard/token_main"
MQTT_TOKEN_OPP_TOPIC = "chessboard/token_opponent"
MQTT_STATUS_TOPIC = "chessboard/status"
MQTT_RESPONSE_TOPIC = "chessboard/response"

# Secrets location on the HA host
SECRET_PATH = "/config/secrets.yaml"

# Client/session identifiers for :class:`lichess_components.LichessClientPool`
CLIENT_NAME_API_MAIN = "client_api_main"
CLIENT_NAME_API_OPPONENT = "client_api_opponent"
CLIENT_NAME_BOARD_MAIN = "client_board_main"
CLIENT_NAME_BOARD_OPPONENT = "client_board_opponent"


class LichessApiHandler(hass.Hass):
    """Coordinate the board's MQTT state with the Lichess sessions and workers."""

    def initialize(self) -> None:
        self.log("AppDaemon LichessApiHandler script initialized!")
        secrets = lh.load_secrets(SECRET_PATH)
        self._current_secret_key = secrets.get("chessboard_secret_key")
        if not self._current_secret_key:
            raise RuntimeError(f"Missing chessboard_secret_key in {SECRET_PATH}.")

        self._board_online = False
        self._token_main = IDLE_LICHESS_TOKEN
        self._token_opponent = IDLE_LICHESS_TOKEN
        self._clients = LichessClientPool(log=self.log)
        self._worker_board_main = LichessWorkerBoard(True, IDLE_GAME_ID, self.log)
        self._worker_board_opponent = LichessWorkerBoard(False, IDLE_GAME_ID, self.log)
        self._worker_event = LichessWorkerEvent(IDLE_LICHESS_TOKEN, self.log)
        self._worker_api = LichessWorkerApi(IDLE_GAME_ID, self.log)
        self._workers = (
            self._worker_api, self._worker_event, self._worker_board_main, self._worker_board_opponent
        )

        self._mqtt = MqttGateway(secrets, self.log)
        for worker in self._workers:
            worker.register_publish_function(self.publish_response)

        self._mqtt.register_handler(MQTT_API_CALL_TOPIC, self._worker_api.perform_api_call, replay_retained=False)
        self._mqtt.register_handler(MQTT_GAME_ID_TOPIC, self._on_mqtt_game_id)
        self._mqtt.register_handler(MQTT_TOKEN_MAIN_TOPIC, self._on_mqtt_token_main)
        self._mqtt.register_handler(MQTT_TOKEN_OPP_TOPIC, self._on_mqtt_token_opponent)
        self._mqtt.register_handler(MQTT_STATUS_TOPIC, self._on_mqtt_chessboard_status)
        self._mqtt.on_connected = self._request_board_state
        self._mqtt.on_disconnected = self._clear_board_state

        # A retained status message can arrive as soon as the network loop starts.
        self._mqtt.connect_and_loop(tuple(
            (topic, 0) for topic in (
                MQTT_API_CALL_TOPIC, MQTT_GAME_ID_TOPIC, MQTT_TOKEN_MAIN_TOPIC,
                MQTT_TOKEN_OPP_TOPIC, MQTT_STATUS_TOPIC,
            )
        ))
        self.log("Initialization complete for LichessApiHandler")

    def terminate(self) -> None:
        if hasattr(self, "_mqtt"):
            self._mqtt.stop()
        if hasattr(self, "_workers"):
            self._clear_board_state()

    def publish_response(self, payload: str) -> None:
        self._mqtt.publish(MQTT_RESPONSE_TOPIC, payload)

    def _request_board_state(self) -> None:
        # Ask the firmware to resend its selections after an adapter restart or reconnect.
        self.publish_response(json.dumps({"type": "adapterReady"}))

    def _read_token(self, payload: str) -> str:
        # Normalize the empty or idle selection before starting any account workers.
        if not payload or payload == IDLE_LICHESS_TOKEN:
            return IDLE_LICHESS_TOKEN
        data = json.loads(payload)
        encrypted = data.get("token") if isinstance(data, dict) else None
        if not isinstance(encrypted, str):
            raise ValueError("Invalid token update")
        return lh.decrypt_message(self._current_secret_key, encrypted) or IDLE_LICHESS_TOKEN

    def _on_mqtt_token_main(self, payload: str) -> None:
        token = self._read_token(payload)
        if token != self._token_main:
            # Retire pending work and the main streams before installing the new account.
            self.log("Lichess main account changed")
            self._worker_api.stop_worker()
            self._worker_api.update_lichess_client_main(None)
            self._worker_event.stop_worker()
            self._worker_board_main.stop_worker()
            self._clients.close(CLIENT_NAME_API_MAIN)
            self._clients.close(CLIENT_NAME_BOARD_MAIN)
            self._token_main = token
        self._start_ready_workers()

    def _on_mqtt_token_opponent(self, payload: str) -> None:
        token = self._read_token(payload)
        if token != self._token_opponent:
            self.log("Lichess opponent account changed")
            self._worker_api.update_lichess_client_opponent(None)
            self._worker_board_opponent.stop_worker()
            self._clients.close(CLIENT_NAME_API_OPPONENT)
            self._clients.close(CLIENT_NAME_BOARD_OPPONENT)
            self._token_opponent = token
        self._start_ready_workers()

    def _on_mqtt_game_id(self, payload: str) -> None:
        refresh = False
        game_id = IDLE_GAME_ID
        if payload and payload != IDLE_GAME_ID:
            data = json.loads(payload)
            game_id = data["game_id"]
            refresh = data.get("refresh") is True
            if not isinstance(game_id, str) or not game_id:
                raise ValueError("Invalid game ID")
        # Record the same target in the API queue and both streams before starting a worker.
        self._worker_api.update_game_id(game_id)
        self._worker_board_main.update_game_id(game_id)
        self._worker_board_opponent.update_game_id(game_id)
        if refresh:
            # Restarting the main board stream requests a full snapshot for the same game ID.
            self._worker_board_main.stop_worker()
        self._start_ready_workers()

    def _on_mqtt_chessboard_status(self, payload: str) -> None:
        if payload == STATUS_ONLINE:
            self.log("Chessboard is online")
            self._board_online = True
            self._start_ready_workers()
            if self._token_main == IDLE_LICHESS_TOKEN:
                self._request_board_state()
        elif payload == STATUS_OFFLINE:
            self.log("Chessboard is offline in LichessApiHandler")
            self._clear_board_state()

    def _client_for(self, name, token):
        # Reuse an existing session for this worker role until the account changes.
        client = self._clients.get(name)
        if client is None and token != IDLE_LICHESS_TOKEN:
            self._clients.set_token(name, token, idle_token=IDLE_LICHESS_TOKEN)
            client = self._clients.get(name)
        return client

    # Each incoming status, token or game ID update can complete the prerequisites.
    def _start_ready_workers(self) -> None:
        if not self._board_online:
            return
        self._worker_api.update_lichess_client_main(self._client_for(CLIENT_NAME_API_MAIN, self._token_main))
        self._worker_api.update_lichess_client_opponent(
            self._client_for(CLIENT_NAME_API_OPPONENT, self._token_opponent)
        )
        self._worker_board_main.update_lichess_client(self._client_for(CLIENT_NAME_BOARD_MAIN, self._token_main))
        self._worker_board_opponent.update_lichess_client(
            self._client_for(CLIENT_NAME_BOARD_OPPONENT, self._token_opponent)
        )
        # Account events need only the main account. Board streams also require an active game ID.
        self._worker_event.update_lichess_token(self._token_main)
        if self._worker_api.run_worker():
            self.publish_response(json.dumps({"type": "mainTokenChanged", "status": "success"}))
        self._worker_event.run_worker()
        self._worker_board_main.run_worker()
        self._worker_board_opponent.run_worker()

    # Stop old runs before releasing sessions so they cannot publish stale board state.
    def _clear_board_state(self) -> None:
        self._board_online = False
        for worker in self._workers:
            worker.stop_worker()
        self._token_main = IDLE_LICHESS_TOKEN
        self._token_opponent = IDLE_LICHESS_TOKEN
        self._worker_api.update_game_id(IDLE_GAME_ID)
        self._worker_api.update_lichess_client_main(None)
        self._worker_api.update_lichess_client_opponent(None)
        for worker in (self._worker_board_main, self._worker_board_opponent):
            worker.update_game_id(IDLE_GAME_ID)
            worker.update_lichess_client(None)
        self._worker_event.update_lichess_token(IDLE_LICHESS_TOKEN)
        self._clients.close_all()
