"""Lichess + MQTT components.

This module contains small building blocks used by an AppDaemon integration:
- A pool for berserk clients/sessions
- An MQTT gateway (paho) with optional TLS
- Worker threads to stream board state/events and to serialize API calls
"""

import asyncio
import berserk
from berserk.exceptions import ResponseError
import threading
import queue
from dataclasses import dataclass
from typing import Callable, Dict, Optional, Tuple
import json
import paho.mqtt.client as paho
import ssl
import httpx
import lichess_helpers as lh

CA_CERT_PATH = "/config/mqttcert.pem"


def _default_log(msg: str, level: str = "INFO") -> None:
    """
    Fallback logger used when AppDaemon (or another framework) does not inject a logger.

    Args:
        msg: Message to log.
        level: Log level label.
    """
    # Minimal fallback logger (AppDaemon will inject its own)
    print(f"[{level}] {msg}")


class LichessSession(berserk.TokenSession):
    def request(self, *args, **kwargs):
        # Bound ordinary API calls. Streaming requests have a separate cancellation path.
        kwargs.setdefault("timeout", (5, 25))
        return super().request(*args, **kwargs)


class LichessClientPool:
    """
    Manages berserk TokenSessions and Clients, keyed by a string.

    This eliminates the duplicated _init_session/_close_session methods.
    """

    def __init__(self, log: Callable[[str, str], None] = _default_log) -> None:
        """
        Initialize the client pool.

        Args:
            log: Logger function accepting (message, level).
        """
        self._log = log
        self._lock = threading.Lock()
        self._sessions: Dict[str, berserk.TokenSession] = {}
        self._clients: Dict[str, berserk.Client] = {}

    def set_token(self, key: str, token: str, *, idle_token: str) -> None:
        """
        (Re)create session+client under `key`.
        If token is idle_token/empty -> closes existing.
        """
        with self._lock:
            self._close_nolock(key)
            if not token or token == idle_token:
                return
            sess = LichessSession(token)
            self._sessions[key] = sess
            self._clients[key] = berserk.Client(sess)

    def get(self, key: str) -> Optional[berserk.Client]:
        """
        Return the cached berserk Client for `key` (or None if not configured).
        """
        with self._lock:
            return self._clients.get(key)

    def close(self, key: str) -> None:
        """
        Close and remove the session/client registered under `key`.
        """
        with self._lock:
            self._close_nolock(key)

    def close_all(self) -> None:
        """
        Close all sessions/clients managed by this pool.
        """
        with self._lock:
            keys = list(self._sessions.keys())
        for k in keys:
            self.close(k)

    def _close_nolock(self, key: str) -> None:
        """
        Internal helper: close and remove a session/client without acquiring the lock.

        Callers must hold `self._lock`.
        """
        sess = self._sessions.pop(key, None)
        self._clients.pop(key, None)
        if sess:
            try:
                sess.close()
            except Exception:
                self._log(f"Failed to close the client session {key}")
                pass


class MqttGateway:
    """
    Thin wrapper around paho MQTT client.
    - handles TLS setup
    - subscribes to topics
    - routes messages to registered topic handlers
    """

    """
        Initialize an MQTT gateway using values from secrets.

        Args:
            secrets: Nested dict containing an mqtt section.
            log: Logger function accepting (message, level).
    """
    def __init__(
        self,
        secrets: Dict[str, Dict[str, str]],
        log: Callable[[str, str], None] = _default_log
    ) -> None:

        # ---- MQTT config ----
        mqtt_cfg = secrets.get("mqtt", {}) or {}
        username = mqtt_cfg.get("username") or None
        password = mqtt_cfg.get("password") or None
        self._tls_enabled = bool(mqtt_cfg.get("mqtt_tls", False))
        ca_cert_path = mqtt_cfg.get("mqtt_ca_cert", CA_CERT_PATH)

        self._host = mqtt_cfg.get("host", "127.0.0.1")
        self._port = int(mqtt_cfg.get("port", 1883))
        self._client_id = mqtt_cfg.get("client_id", "appdaemon-lichess")
        self._log = log

        self._client = paho.Client(
            paho.CallbackAPIVersion.VERSION2,
            client_id=self._client_id,
            protocol=paho.MQTTv311,
            clean_session=False,
        )

        if username is not None:
            self._client.username_pw_set(username, password=password)

        if self._tls_enabled:
            if not ca_cert_path:
                raise ValueError("TLS enabled but ca_cert_path not provided.")
            self._client.tls_set(
                ca_certs=ca_cert_path,
                certfile=None,
                keyfile=None,
                cert_reqs=ssl.CERT_REQUIRED,
                tls_version=ssl.PROTOCOL_TLS_CLIENT,
            )

        self._handlers: Dict[str, Callable[[str], None]] = {}
        self._subscriptions: Tuple[Tuple[str, int], ...] = tuple()
        self._ignore_retained = set()
        self.on_connected: Optional[Callable[[], None]] = None
        self.on_disconnected: Optional[Callable[[], None]] = None

        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message

    def register_handler(self, topic: str, handler: Callable[[str], None], *, replay_retained=True) -> None:
        """
        Register a handler callback for an MQTT topic.

        The handler is called with the decoded payload (string) whenever a message on `topic` arrives.
        """
        self._handlers[topic] = handler
        if not replay_retained:
            self._ignore_retained.add(topic)

    def connect_and_loop(self, subscriptions: Tuple[Tuple[str, int], ...]) -> None:
        """
        Connect to the broker and start the network loop in a background thread.

        Args:
            subscriptions: Tuple of (topic, qos) pairs to subscribe to after connecting.
        """
        self._subscriptions = subscriptions
        self._client.reconnect_delay_set(min_delay=1, max_delay=30)
        self._client.connect_async(self._host, self._port, keepalive=60)
        self._client.loop_start()

    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
        """
        Publish an MQTT message.
        """
        self._client.publish(topic, payload=payload, qos=qos, retain=retain)

    def stop(self) -> None:
        """
        Stop the MQTT loop and disconnect (best-effort).
        """
        try:
            self._client.loop_stop()
        finally:
            try:
                self._client.disconnect()
            except Exception:
                pass

    # ---- callbacks ----

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        """
        paho callback: invoked on successful/failed connection.
        """
        if reason_code.is_failure:
            self._log(f"MQTT connection failed ({reason_code})", level="ERROR")
            return
        self._log("MQTT connected, subscribing to topics...")
        if self._subscriptions:
            client.subscribe(list(self._subscriptions))
        self._log(
            f"MQTT ready in LichessApiHandler via paho. host={self._host}, port={self._port}, tls={'on' if self._tls_enabled else 'off'}"
        )
        if self.on_connected:
            self.on_connected()

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        """
        paho callback: invoked when the client disconnects.
        """
        self._log(f"MQTT disconnected ({reason_code})")
        if self.on_disconnected:
            self.on_disconnected()

    def _on_message(self, client, userdata, msg):
        """
        paho callback: invoked on every incoming message; routes to registered handlers.
        """
        # Retained state can be restored at subscription time. Commands must arrive live.
        if msg.retain and msg.topic in self._ignore_retained:
            return
        payload = lh.payload_to_str(msg.payload)
        if payload is None:
            return
        handler = self._handlers.get(msg.topic)
        if handler:
            try:
                handler(payload)
            except Exception as error:
                self._log(f"MQTT handler failed for {msg.topic} ({type(error).__name__})", level="WARNING")


def _run_until_stopped(stop, operation):
    """Cancel HTTP reads and close the response when a worker is superseded."""

    async def run():
        task = asyncio.create_task(operation())
        try:
            while not stop.is_set():
                done, _ = await asyncio.wait({task}, timeout=0.1)
                if done:
                    return await task
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    if not stop.is_set():
        return asyncio.run(run())


class _StreamWorker:
    """Own a cancellation event and immutable inputs for each stream run."""

    def __init__(self, log):
        self._log = log
        self._lock = threading.Lock()
        self._thread = None
        self._stop = None
        self._publish = None

    def register_publish_function(self, publish_function):
        self._publish = publish_function

    def is_any_thread_alive(self):
        return bool(self._thread and self._thread.is_alive())

    # Each run gets its own stop event and the client or token active when it started.
    def _start(self, target, *args):
        with self._lock:
            if self._stop is not None and not self._stop.is_set() and self.is_any_thread_alive():
                return
            self._stop = threading.Event()
            self._thread = threading.Thread(target=target, args=(self._stop, *args), daemon=True)
            self._thread.start()

    def stop_worker(self):
        with self._lock:
            if self._stop is not None:
                self._stop.set()

    # An old stream can yield once more after a restart. Only the current run may publish.
    def _publish_current(self, stop, event):
        with self._lock:
            if self._stop is stop and not stop.is_set() and self._publish is not None:
                self._publish(json.dumps(event))


class _LichessStreamWorker(_StreamWorker):
    def _stream(self, stop, token, endpoint, process):
        async def receive():
            async with httpx.AsyncClient(timeout=httpx.Timeout(25.0, connect=5.0)) as client:
                async with client.stream(
                    "GET", f"https://lichess.org/api/{endpoint}",
                    headers={"Authorization": f"Bearer {token}"},
                ) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        if stop.is_set() or (line and process(stop, json.loads(line))):
                            return True
            return False

        while not stop.is_set():
            try:
                # A terminal game event ends the run. EOF on its own merits a reconnect.
                if _run_until_stopped(stop, receive):
                    return
            except Exception as error:
                if not stop.is_set():
                    self._log(f"Lichess stream interrupted ({type(error).__name__})", level="WARNING")
            stop.wait(3)


class LichessWorkerBoard(_LichessStreamWorker):
    def __init__(self, idle_game_id="idle", log=lh.default_log):
        super().__init__(log)
        self._idle_game_id = idle_game_id
        self._current_game_id = idle_game_id
        self._token = None

    def update_game_id(self, game_id):
        if game_id != self._current_game_id:
            self.stop_worker()
            self._current_game_id = game_id

    def update_token(self, token):
        if token != self._token:
            self.stop_worker()
            self._token = token

    def run_worker(self):
        game_id = self._current_game_id
        if not self._token or self._token == "idle" or game_id == self._idle_game_id:
            return

        def process(stop, event):
            self._publish_current(stop, lh.reduce_response_board(game_id, event))
            return lh.check_game_over(event)

        self._start(self._stream, self._token, f"board/game/stream/{game_id}", process)


class LichessWorkerEvent(_LichessStreamWorker):
    def __init__(self, idle_token="idle", log=lh.default_log):
        super().__init__(log)
        self._idle_token = idle_token
        self._token = idle_token

    def update_lichess_token(self, token):
        if token != self._token:
            self.stop_worker()
            self._token = token

    def run_worker(self):
        if self._token and self._token != self._idle_token:
            self._start(self._stream, self._token, "stream/event", self._process)

    def _process(self, stop, event):
        reduced = lh.reduce_response_event(event)
        if reduced is not None:
            self._publish_current(stop, reduced)
        return False


_MOVE_CALLS = {"makeMove", "makeMoveOpponent"}
_START_CALL_REPLIES = {
    "createGame": "createdGameId",
    "acceptChallenge": "acceptChallenge",
    "joinTournamentByName": "tournamentJoinedByName",
    "joinTournamentById": "tournamentJoinedById",
}
_OPPONENT_CALLS = {"makeMoveOpponent", "resignOpponent", "drawOpponent"}
_GAME_CALLS = _MOVE_CALLS | _OPPONENT_CALLS | {
    "abort", "resign", "claim-victory", "draw", "takeback", "writeChatMessage",
}


@dataclass(frozen=True, repr=False)
class _ApiRequest:
    data: dict
    call_type: str
    main_client: Optional[berserk.Client]
    opponent_client: Optional[berserk.Client]
    game_id: Optional[str]
    game_generation: int


class LichessWorkerApi:
    """Serialize API calls within a run and keep queued calls in their original context."""

    def __init__(self, idle_game_id="idle", log=lh.default_log):
        self._idle_game_id = idle_game_id
        self._game_id = idle_game_id
        self._game_generation = 0
        self._seek_stop = None
        self._main_token = None
        self._main_client = None
        self._opponent_client = None
        self._log = log
        self._publish = None
        self._lock = threading.Lock()
        self._thread = None
        self._requests = None
        self._stop = None

    def register_publish_function(self, publish_function):
        self._publish = publish_function

    # The generation catches a switch away from a game and then back to the same ID.
    def update_game_id(self, game_id):
        with self._lock:
            if game_id != self._game_id:
                if game_id != self._idle_game_id:
                    self._cancel_seek()
                self._game_id = game_id
                self._game_generation += 1

    def update_lichess_client_main(self, client, token=None):
        with self._lock:
            if client is not self._main_client:
                self._cancel_seek()
            self._main_client = client
            self._main_token = token

    def update_lichess_client_opponent(self, client):
        with self._lock:
            self._opponent_client = client

    def is_any_thread_alive(self):
        return bool(self._thread and self._thread.is_alive())

    def run_worker(self):
        with self._lock:
            if self._main_client is None or self._requests is not None:
                return False
            self._stop = threading.Event()
            # Keep each run's queue with that run so a restart never consumes its old requests.
            self._requests = queue.Queue()
            self._thread = threading.Thread(
                target=self._consume, args=(self._requests, self._stop), daemon=True
            )
            self._thread.start()
            return True

    def _cancel_seek(self):
        if self._seek_stop is not None:
            self._seek_stop.set()
            self._seek_stop = None

    def _seek(self, request, token, stop):
        data = request.data

        def reply(reply_type, status):
            with self._lock:
                if self._seek_stop is stop and self._publish:
                    self._publish(json.dumps({
                        "type": reply_type, "status": status, "kind": "seek", "id": "seek",
                        "request_id": data.get("request_id"),
                    }))

        async def receive():
            async with asyncio.timeout(115):
                async with httpx.AsyncClient(timeout=httpx.Timeout(25.0, connect=5.0)) as client:
                    async with client.stream(
                        "POST", "https://lichess.org/api/board/seek",
                        headers={"Authorization": f"Bearer {token}"},
                        data={
                            "time": data.get("time_m", 15), "increment": data.get("increment", 0),
                            "rated": str(bool(data.get("rated"))).lower(),
                            "variant": "standard", "color": data.get("color", "random"),
                        },
                    ) as response:
                        response.raise_for_status()
                        reply("createdGameId", "success")
                        async for _ in response.aiter_lines():
                            pass

        try:
            _run_until_stopped(stop, receive)
        except Exception as error:
            if not stop.is_set():
                self._log(f"Lichess seek ended ({type(error).__name__})", level="WARNING")
                reply("seekFailed", "failed")
        finally:
            with self._lock:
                if self._seek_stop is stop:
                    self._seek_stop = None

    def stop_worker(self):
        with self._lock:
            self._cancel_seek()
            if self._requests is not None:
                self._stop.set()
                self._requests.put(None)
                self._requests = None

    def perform_api_call(self, payload):
        if not payload or payload == "idle":
            return
        try:
            data = json.loads(payload)
            call_type = data.get("type") if isinstance(data, dict) else None
            if not isinstance(call_type, str):
                raise ValueError("Missing API call type")
        except ValueError:
            self._log("Ignoring malformed Lichess API request", level="WARNING")
            return

        with self._lock:
            if call_type == "cancelSeek":
                self._cancel_seek()
                return
            game_id = data.get("game_id", self._game_id) if call_type in _GAME_CALLS else None
            # Capture the sessions and game generation when the command enters the queue.
            request = _ApiRequest(
                data, call_type, self._main_client, self._opponent_client, game_id, self._game_generation
            )
            if self._requests is not None:
                if call_type == "createGame" and data.get("opponentname") == "random":
                    if self._seek_stop is None and self._main_token and self._game_id == self._idle_game_id:
                        self._seek_stop = threading.Event()
                        threading.Thread(
                            target=self._seek, args=(request, self._main_token, self._seek_stop),
                            daemon=True,
                        ).start()
                        return
                else:
                    self._requests.put(request)
                    return
        self._report_failed_request(request)

    # Use identity for client sessions so a replacement invalidates queued calls.
    def _matches_context(self, request):
        if request.call_type in _GAME_CALLS and (
            request.game_id in (None, "", self._idle_game_id)
            or request.game_id != self._game_id
            or request.game_generation != self._game_generation
        ):
            return False
        if request.call_type in _OPPONENT_CALLS:
            return request.opponent_client is not None and request.opponent_client is self._opponent_client
        if request.call_type == "createGame" and (
            request.opponent_client is not self._opponent_client or self._game_id != self._idle_game_id
            or request.game_generation != self._game_generation
        ):
            return False
        return request.main_client is not None and request.main_client is self._main_client

    def _consume(self, requests, stop):
        while not stop.is_set():
            request = requests.get()
            if request is None or stop.is_set():
                return
            with self._lock:
                current = self._matches_context(request)
            if not current:
                self._report_failed_request(request)
                continue
            response = None
            try:
                response = self._dispatch(request)
                status = "success"
            except ResponseError as error:
                self._log(f"Lichess API request returned HTTP {error.status_code}", level="WARNING")
                status = "failed" if 400 <= error.status_code < 500 else "unknown"
            except Exception as error:
                self._log(f"Lichess API call failed ({type(error).__name__})", level="WARNING")
                # A transport error may occur after the server has already applied a move.
                status = "unknown"

            # A game or account change can make any in-flight response stale, including errors.
            with self._lock:
                if stop.is_set() or not self._matches_context(request):
                    continue
                if response is not None and self._publish is not None:
                    reply = json.loads(response)
                    reply["request_id"] = request.data.get("request_id")
                    self._publish(json.dumps(reply))
                elif status != "success" and request.call_type in _START_CALL_REPLIES:
                    self._report_failed_request(request)
                self._move_result(request, status)

    def _report_failed_request(self, request):
        if request.call_type in _START_CALL_REPLIES and self._publish is not None:
            self._publish(json.dumps({
                "type": _START_CALL_REPLIES[request.call_type], "status": "failed",
                "id": request.data.get("id"), "request_id": request.data.get("request_id"),
            }))
        self._move_result(request, "failed")

    # The firmware correlates this API reply by request ID and commits via the board stream.
    def _move_result(self, request, status):
        if request.call_type in _MOVE_CALLS and self._publish is not None:
            self._publish(json.dumps({
                "type": "moveResult",
                "status": status,
                "id": request.game_id,
                "move": request.data.get("move"),
                "request_id": request.data.get("request_id"),
            }))

    def _dispatch(self, request):
        data = request.data
        client = request.main_client
        opponent = request.opponent_client
        game_id = request.game_id

        match request.call_type:
            case "getAccountInfoMain":
                return lh.getAccountInfoMain(client, self_log=self._log)
            case "abortRunningGames":
                lh.abortRunningGames(client, self_log=self._log)
            case "withdrawTournament" | "withdrawTornament":
                lh.withdrawTournament(data, client, self_log=self._log)
            case "joinTournamentByName":
                return lh.joinTournamentByName(data, client, self_log=self._log)
            case "joinTournamentById":
                return lh.joinTournamentById(data, client, self_log=self._log)
            case "acceptChallenge":
                return lh.acceptChallenge(data, client, self_log=self._log)
            case "createGame":
                return lh.createGame(data, client, opponent, self_log=self._log)
            case "abort":
                lh.abort(client, game_id, self_log=self._log)
            case "resign":
                lh.resign(client, game_id, self_log=self._log)
            case "claim-victory":
                lh.claimVictory(client, game_id, self_log=self._log)
            case "makeMove":
                lh.makeMove(data, client, game_id, self_log=self._log)
            case "draw":
                lh.draw(data, client, game_id, self_log=self._log)
            case "takeback":
                lh.takeback(data, client, game_id, self_log=self._log)
            case "writeChatMessage":
                lh.writeChatMessage(data, client, game_id, self_log=self._log)
            case "makeMoveOpponent":
                lh.makeMoveOpponent(data, opponent, game_id, self_log=self._log)
            case "resignOpponent":
                lh.resignOpponent(opponent, game_id, self_log=self._log)
            case "drawOpponent":
                lh.drawOpponent(data, opponent, game_id, self_log=self._log)
            case _:
                self._log("Ignoring unsupported Lichess API request", level="WARNING")
