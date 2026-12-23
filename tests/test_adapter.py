import asyncio
from contextlib import asynccontextmanager
import json
import sys
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from berserk.exceptions import ResponseError
from requests import Response

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ha_lichess_adapter"))

import LichessApiHandler as app
import lichess_components as components
import lichess_helpers as helpers


class HelperTests(unittest.TestCase):
    # Use the same input shapes as berserk and keep HTTP calls behind a fake client.
    def test_game_full_and_game_state_use_the_same_nested_clocks_and_moves(self):
        state = {
            "type": "gameState", "status": "started", "moves": "e2e4 e7e5",
            "wtime": timedelta(milliseconds=12525), "btime": 15250,
        }
        snapshot = helpers.reduce_response_board("game0001", {"type": "gameFull", "state": state})
        update = helpers.reduce_response_board("game0001", state)
        for key in ("state", "n", "last", "moves", "wtime_ms", "btime_ms"):
            self.assertEqual(snapshot[key], update[key])
        self.assertEqual(snapshot["n"], 2)
        self.assertEqual(snapshot["last"], "e7e5")
        self.assertEqual(snapshot["wtime_ms"], 12525)
        state["moves"] = ""
        empty = helpers.reduce_response_board("game0001", state)
        self.assertEqual((empty["n"], empty["last"], empty["moves"]), (0, "", ""))

    def test_takeback_boolean_and_legacy_strings(self):
        client = Mock()
        for value, expected in ((False, False), (True, True), ("no", False), ("yes", True)):
            with self.subTest(value=value):
                helpers.takeback({"parameter": value}, client, "game0001")
                client.board.handle_takeback_offer.assert_called_with(game_id="game0001", accept=expected)
        with self.assertRaises(ValueError):
            helpers.takeback({"parameter": "maybe"}, client, "game0001")
        self.assertEqual(client.board.handle_takeback_offer.call_count, 4)

    def test_create_distinguishes_direct_challenge_and_ai(self):
        client = Mock()
        opponent = Mock()
        client.challenges.create.return_value = {"id": "challeng"}
        client.challenges.create_ai.return_value = {"id": "game0001"}
        for name, kind, expected_id in (
            ("opponent", "challenge", "challeng"),
            ("AI_2", "game", "game0001"),
        ):
            with self.subTest(name=name):
                response = json.loads(helpers.createGame(
                    {"opponentname": name, "request_id": "test1"}, client, opponent
                ))
                self.assertEqual(response["status"], "success")
                self.assertEqual(response["id"], expected_id)
                self.assertEqual(response["kind"], kind)
                self.assertEqual(response["request_id"], "test1")
        opponent.challenges.accept.assert_not_called()
        helpers.createGame({"opponentname": "opponent", "otb": "yes"}, client, opponent)
        opponent.challenges.accept.assert_called_once_with("challeng")

    def test_accept_returns_success_when_berserk_returns_none(self):
        client = Mock()
        client.challenges.accept.return_value = None
        response = json.loads(helpers.acceptChallenge({"id": "challeng"}, client))
        self.assertEqual(response["status"], "success")
        client.challenges.accept.assert_called_once_with(challenge_id="challeng")
        client.challenges.accept.side_effect = RuntimeError
        response = json.loads(helpers.acceptChallenge({"id": "challeng"}, client))
        self.assertEqual(response["status"], "failed")

    def test_outgoing_challenge_does_not_prompt_to_accept_it(self):
        challenge = {"id": "challeng", "direction": "out"}
        self.assertIsNone(helpers.reduce_response_event({"type": "challenge", "challenge": challenge}))
        challenge["direction"] = "in"
        event = helpers.reduce_response_event({"type": "challenge", "challenge": challenge})
        self.assertEqual(event["gameId"], "challeng")

    def test_arena_reports_missing_categories_and_failed_joins(self):
        client = Mock()
        request = {
            "tournamentStatus": "created", "tournamentName": "Test Arena",
            "limit": 300, "increment": 3,
        }
        client.tournaments.get.return_value = {}
        missing = json.loads(helpers.joinTournamentByName(request, client, Mock()))
        self.assertEqual((missing["type"], missing["status"], missing["id"]),
                         ("tournamentJoinedByName", "failed", ""))
        client.tournaments.join_arena.assert_not_called()

        client.tournaments.get.return_value = {"created": [{
            "id": "arena001", "fullName": "Test Arena", "createdBy": "lichess",
            "system": "arena", "clock": {"limit": 300, "increment": 3},
            "startsAt": datetime.now(timezone.utc),
        }]}
        client.tournaments.join_arena.side_effect = TimeoutError
        failed = json.loads(helpers.joinTournamentByName(request, client, Mock()))
        self.assertEqual(failed["status"], "failed")
        rejoin = json.loads(helpers.joinTournamentById({"id": "arena001"}, client, Mock()))
        self.assertEqual((rejoin["type"], rejoin["status"], rejoin["id"]),
                         ("tournamentJoinedById", "failed", "arena001"))

        client.tournaments.join_arena.side_effect = None
        joined = json.loads(helpers.joinTournamentByName(request, client, Mock()))
        self.assertEqual((joined["status"], joined["id"]), ("success", "arena001"))
        client.tournaments.join_arena.assert_called_with(tournament_id="arena001", should_pair_immediately=True)


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.worker = components.LichessWorkerApi(log=Mock())
        self.worker.update_lichess_client_main(self.client)
        self.worker.update_game_id("game0001")
        self.assertTrue(self.worker.run_worker())
        self.addCleanup(self.worker.stop_worker)
        self.delivered = threading.Event()
        self.responses = []

        def publish(payload):
            self.responses.append(json.loads(payload))
            self.delivered.set()

        self.worker.register_publish_function(publish)

    def send_move(self, move, game_id):
        self.worker.perform_api_call(json.dumps({
            "type": "makeMove", "game_id": game_id, "move": move, "request_id": move,
        }))

    def test_public_seek_is_cancellable_and_does_not_block_moves(self):
        entered = threading.Event()
        closed = threading.Event()

        class Response:
            def raise_for_status(self):
                pass

            async def aiter_lines(self):
                entered.set()
                await asyncio.Event().wait()
                yield ""

        class Client:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                pass

            @asynccontextmanager
            async def stream(self, *args, **kwargs):
                try:
                    yield Response()
                finally:
                    closed.set()

        self.worker.update_game_id("idle")
        self.worker.update_lichess_client_main(self.client, "fixture-token")
        with patch.object(components.httpx, "AsyncClient", return_value=Client()):
            self.worker.perform_api_call(
                '{"type":"createGame","opponentname":"random","request_id":"seek1"}'
            )
            self.assertTrue(entered.wait(3))
            self.worker.perform_api_call(
                '{"type":"createGame","opponentname":"random","request_id":"seek2"}'
            )
            self.assertEqual(self.responses[-1]["status"], "failed")
            self.assertEqual(self.responses[-1]["request_id"], "seek2")

            self.delivered.clear()
            self.worker.update_game_id("game0001")
            self.send_move("e2e4", "game0001")
            self.assertTrue(self.delivered.wait(3))
            self.assertEqual(self.responses[-1]["type"], "moveResult")
            self.assertEqual(self.responses[-1]["status"], "success")
            self.assertTrue(closed.wait(3))

    def test_start_commands_reply_while_the_worker_is_offline(self):
        self.worker.stop_worker()
        for request, reply in (
            ("createGame", "createdGameId"), ("acceptChallenge", "acceptChallenge"),
            ("joinTournamentByName", "tournamentJoinedByName"),
        ):
            self.worker.perform_api_call(json.dumps({"type": request, "request_id": request}))
            self.assertEqual(self.responses[-1]["type"], reply)
            self.assertEqual(self.responses[-1]["request_id"], request)
            self.assertEqual(self.responses[-1]["status"], "failed")

    def test_queued_requests_use_original_game_generation(self):
        in_flight = threading.Event()
        unblock = threading.Event()
        self.addCleanup(unblock.set)

        def make_move(*, game_id, move):
            if move == "e2e4":
                in_flight.set()
                if not unblock.wait(3):
                    raise TimeoutError

        self.client.board.make_move.side_effect = make_move
        self.send_move("e2e4", "game0001")
        self.assertTrue(in_flight.wait(3))
        self.send_move("d2d4", "game0001")
        self.worker.update_game_id("game0002")
        self.worker.update_game_id("game0001")
        self.send_move("g1f3", "game0001")
        unblock.set()
        finished = threading.Event()
        self.client.tournaments.withdraw_arena.side_effect = lambda _: finished.set()
        self.worker.perform_api_call('{"type":"withdrawTournament","id":"arena001"}')
        self.assertTrue(finished.wait(3))
        moves = [call.kwargs["move"] for call in self.client.board.make_move.call_args_list]
        self.assertEqual(moves, ["e2e4", "g1f3"])
        self.assertEqual([msg["status"] for msg in self.responses], ["failed", "success"])

    def test_restart_discards_old_queue_and_does_not_consume_old_stop_signal(self):
        in_flight = threading.Event()
        unblock = threading.Event()
        self.addCleanup(unblock.set)

        def make_move(*, game_id, move):
            if game_id == "game0001":
                in_flight.set()
                if not unblock.wait(3):
                    raise TimeoutError

        self.client.board.make_move.side_effect = make_move
        self.send_move("e2e4", "game0001")
        self.assertTrue(in_flight.wait(3))
        first_thread = self.worker._thread
        self.send_move("d2d4", "game0001")
        self.worker.stop_worker()
        self.worker.update_game_id("game0002")
        self.assertTrue(self.worker.run_worker())
        self.send_move("c2c4", "game0002")
        self.assertTrue(self.delivered.wait(3))
        unblock.set()
        first_thread.join(3)
        self.assertFalse(first_thread.is_alive())
        self.assertEqual(
            [call.kwargs for call in self.client.board.make_move.call_args_list],
            [{"game_id": "game0001", "move": "e2e4"}, {"game_id": "game0002", "move": "c2c4"}],
        )
        self.assertEqual(self.responses, [{
            "type": "moveResult", "status": "success", "id": "game0002",
            "move": "c2c4", "request_id": "c2c4",
        }])

    def test_withdraw_accepts_current_and_legacy_names(self):
        completed = threading.Event()
        called = []

        def withdraw(arena):
            called.append(arena)
            if len(called) == 2:
                completed.set()

        self.client.tournaments.withdraw_arena.side_effect = withdraw
        for call_type in ("withdrawTournament", "withdrawTornament"):
            self.worker.perform_api_call(json.dumps({"type": call_type, "id": "arena001"}))
        self.assertTrue(completed.wait(3))
        self.assertEqual(called, ["arena001", "arena001"])

    def test_move_failure_reports_request_and_distinguishes_uncertain_delivery(self):
        response = Response()
        response.status_code = 400
        response.reason = "Move rejected"
        self.client.board.make_move.side_effect = ResponseError(response)
        self.send_move("e2e4", "game0001")
        self.assertTrue(self.delivered.wait(3))
        self.assertEqual(self.responses[-1]["status"], "failed")
        self.assertEqual(self.responses[-1]["request_id"], "e2e4")
        self.assertEqual(self.responses[-1]["id"], "game0001")

        self.delivered.clear()
        self.client.board.make_move.side_effect = TimeoutError
        self.send_move("d2d4", "game0001")
        self.assertTrue(self.delivered.wait(3))
        self.assertEqual(self.responses[-1]["status"], "unknown")

    def test_in_flight_error_is_ignored_after_game_change(self):
        in_flight = threading.Event()
        unblock = threading.Event()
        self.addCleanup(unblock.set)

        def make_move(*, game_id, move):
            if game_id == "game0001":
                in_flight.set()
                unblock.wait(3)
                raise TimeoutError

        self.client.board.make_move.side_effect = make_move
        self.send_move("e2e4", "game0001")
        self.assertTrue(in_flight.wait(3))
        self.worker.update_game_id("game0002")
        self.send_move("d2d4", "game0002")

        # A later command on the same worker marks the end of both move attempts.
        completed = threading.Event()
        self.client.tournaments.withdraw_arena.side_effect = lambda _: completed.set()
        self.worker.perform_api_call('{"type":"withdrawTournament","id":"arena001"}')
        unblock.set()
        self.assertTrue(completed.wait(3))
        self.assertEqual([(msg["id"], msg["status"]) for msg in self.responses], [("game0002", "success")])


class AdapterStartupTests(unittest.TestCase):
    def test_both_startup_message_orders_and_no_token_values_in_logs(self):
        for online_first in (True, False):
            with self.subTest(online_first=online_first):
                handlers = {}
                messages = (
                    (app.MQTT_STATUS_TOPIC, "online"),
                    (app.MQTT_TOKEN_MAIN_TOPIC, '{"token":"fixture"}'),
                )
                if not online_first:
                    messages = tuple(reversed(messages))

                def register(topic, handler, **kwargs):
                    handlers[topic] = handler

                def connect(subscriptions):
                    for topic, payload in messages:
                        handlers[topic](payload)

                fake_gateway = Mock()
                fake_gateway.register_handler.side_effect = register
                fake_gateway.connect_and_loop.side_effect = connect
                fake_app = SimpleNamespace(log=Mock())
                for name, function in vars(app.LichessApiHandler).items():
                    if not name.startswith("__") and callable(function):
                        setattr(fake_app, name, function.__get__(fake_app))
                with (
                    patch.object(app, "MqttGateway", return_value=fake_gateway),
                    patch.object(helpers, "load_secrets", return_value={"chessboard_secret_key": "test-only"}),
                    patch.object(helpers, "decrypt_message", return_value="fixture-account-token"),
                    patch.object(components.LichessWorkerEvent, "run_worker"),
                ):
                    fake_app.initialize()
                    try:
                        self.assertTrue(fake_app._worker_api.is_any_thread_alive())
                        self.assertNotIn("fixture-account-token", str(fake_app.log.call_args_list))
                        handlers[app.MQTT_STATUS_TOPIC]("offline")
                        self.assertIsNone(fake_app._worker_api._requests)
                    finally:
                        fake_app.terminate()

    def test_mqtt_connect_starts_the_background_loop(self):
        gateway = components.MqttGateway({}, Mock())
        gateway._client = Mock()
        gateway.connect_and_loop((("chessboard/status", 0),))
        gateway._client.connect.assert_not_called()
        gateway._client.connect_async.assert_called_once()
        gateway._client.loop_start.assert_called_once()

    def test_board_worker_closes_an_idle_response_when_refreshed(self):
        entered = threading.Event()
        released = threading.Event()

        class Heartbeats:
            def raise_for_status(self):
                pass

            async def aiter_lines(self):
                entered.set()
                yield ""
                await asyncio.Event().wait()

        class Client:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                pass

            @asynccontextmanager
            async def stream(self, *args, **kwargs):
                try:
                    yield Heartbeats()
                finally:
                    released.set()

        worker = components.LichessWorkerBoard(log=Mock())
        worker.update_game_id("game0001")
        worker.update_token("fixture-token")
        with patch.object(components.httpx, "AsyncClient", return_value=Client()):
            worker.run_worker()
            try:
                self.assertTrue(entered.wait(3))
            finally:
                worker.stop_worker()
            self.assertTrue(released.wait(3))

    def test_mqtt_callback_does_not_replay_retained_commands_or_log_payload(self):
        log = Mock()
        gateway = components.MqttGateway({}, log)
        handler = Mock(side_effect=ValueError("test-only-value"))
        gateway.register_handler(app.MQTT_API_CALL_TOPIC, handler, replay_retained=False)
        packet = SimpleNamespace(topic=app.MQTT_API_CALL_TOPIC, payload=b"test-only-value", retain=True)
        gateway._on_message(None, None, packet)
        handler.assert_not_called()
        packet.retain = False
        gateway._on_message(None, None, packet)
        handler.assert_called_once()
        self.assertNotIn("test-only-value", str(log.call_args_list))


if __name__ == "__main__":
    unittest.main()
