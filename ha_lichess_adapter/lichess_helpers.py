"""Utility helpers for interacting with the Lichess API client and stream payloads.

This module intentionally keeps most helpers small and dependency-light. Many functions
return JSON strings/dicts that are forwarded to other components (e.g., UI or AppDaemon).
"""

import json
import yaml
from datetime import timedelta, datetime, timezone

def get_secret(key, path="./secrets.yaml"):
    """
    Load a single secret value from a YAML file.

    Args:
        key: Secret key to look up.
        path: Path to the YAML file.

    Returns:
        The value for `key` if present, otherwise an empty string.
    """
    with open(path, "r") as file:
        secrets = yaml.safe_load(file)
    return secrets.get(key, "")

def load_secrets(path: str="./secrets.yaml") -> dict:
    """Load YAML secrets from a local file path."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except FileNotFoundError as e:
        raise RuntimeError(f"Secrets file not found: {path}") from e
    except Exception as e:
        raise RuntimeError(f"Failed to load secrets.yaml: {e}") from e

def default_log(msg: str, level: str="INFO") -> None:
    """
    Fallback logger.

    AppDaemon typically injects its own logger. This helper keeps the module usable
    outside of AppDaemon (e.g., during local testing).
    """
    # Minimal fallback logger (AppDaemon will inject its own)
    print(f"[{level}] {msg}")

def payload_to_str(payload):
    """
    Convert a payload into a safe UTF-8 string.

    Handles bytes (strict decode first, then replacement), strings, and arbitrary
    objects via `str()`. Returns None if conversion is not possible.
    """
    if payload is None:
        return None
    if isinstance(payload, bytes):
        try:
            return payload.decode("utf-8", errors="strict")
        except Exception:
            try:
                return payload.decode("utf-8", errors="replace")
            except Exception:
                return None
    if isinstance(payload, str):
        return payload
    try:
        return str(payload)
    except Exception:
        return None

def concat_values(val1, val2, sep='<+>'):
    """
    Concatenate two values into a single string using a separator.
    """
    return val1 + sep + val2

def split_concated_values(val: str, sep='<+>'):
    """
    Split a concatenated string created by `concat_values` back into parts.
    """
    return val.split(sep)

def parse_username_string(input_string):
    """
    Parse a username string and optional AI level.

    Expected format for AI opponents is `AI_<level>` with level 1..8.
    Returns a tuple of (username, level). Level is 0 for human opponents.
    """
    username = input_string
    level = 0
    if input_string.startswith("AI_") and len(input_string) == 4:
        parts = input_string.split("_")
        if len(parts) == 2 and parts[1].isdigit():
            username = parts[0]
            level = int(parts[1])
            if level < 1 or level > 8:
                level = 1
    return username, level

def decrypt_message(current_secret_key, hex_string):
    """
    Decrypt a hex-encoded XOR-encrypted string using the current secret key.

    If the payload is not decryptable (invalid hex, missing key, or special
    sentinel values), the original value is returned unchanged.
    """
    decrypted = hex_string
    if (hex_string is not None and hex_string not in ("idle", "unknown", "unavailable", "") and current_secret_key is not None and current_secret_key != ""):
        try:
            encrypted_bytes = bytes.fromhex(hex_string)
            # XOR-decrypt each byte with the repeating secret key
            decrypted = "".join(
                chr(b ^ ord(current_secret_key[i % len(current_secret_key)]))
                for i, b in enumerate(encrypted_bytes)
            )
        except ValueError as e:
            # just pass
            decrypted = hex_string
    return decrypted

def td_to_sec(x):
    """
    Normalize a duration-like value to seconds.

    Supports:
    - `timedelta` (total seconds)
    - `datetime` (timestamp seconds; defensive fallback)
    - numeric millisecond values (legacy fallback)
    """
    if x is None:
        return 0
    if isinstance(x, timedelta):
        return int(round(x.total_seconds()))
    if isinstance(x, datetime):
        # Defensive: some callers may send absolute datetimes instead of durations.
        # Berserk should not send absolute datetimes for clocks,
        # but if it does, treat it as 0 or extract seconds safely
        return int(x.timestamp())
    # fallback if it ever becomes ms-int again
    return int(round(int(x) / 1000))

def check_game_over(event):
    """Stop the board stream only after a terminal game state."""
    event_type = event.get("type")
    if event_type == "gameFull":
        event = event.get("state", {})
    return (
        event_type in {"gameState", "gameFull"}
        and event.get("status", "started") not in {"created", "started"}
    )


def reduce_response_board(gid, event):
    """Forward the same move history and clocks for updates and full snapshots."""
    event_type = event.get("type")
    if event_type in {"gameState", "gameFull"}:
        state = event.get("state", {}) if event_type == "gameFull" else event
        # Preserve the full move list in a consistent format for firmware prefix checks.
        moves = (state.get("moves") or "").split()

        # berserk can return clock values as timedeltas. The firmware expects milliseconds.
        def milliseconds(field):
            value = state.get(field)
            if isinstance(value, timedelta):
                return int(value.total_seconds() * 1000)
            if isinstance(value, (int, float)):
                return int(value)
            return None

        reduced = {
            "type": event_type,
            "state": state.get("status", ""),
            "win": {"white": "w", "black": "b"}.get(state.get("winner"), ""),
            "wdraw": int(bool(state.get("wdraw"))),
            "bdraw": int(bool(state.get("bdraw"))),
            "wback": int(bool(state.get("wtakeback"))),
            "bback": int(bool(state.get("btakeback"))),
            "n": len(moves),
            "last": moves[-1] if moves else "",
            "moves": " ".join(moves),
            "id": gid,
        }
        for color in ("w", "b"):
            clock = milliseconds(color + "time")
            if clock is not None and clock >= 0:
                reduced[color + "time_ms"] = clock
                increment = milliseconds(color + "inc") or 0
                reduced[color + "clk"] = f"{round(clock / 1000)}+{round(increment / 1000)}"

        if event_type == "gameFull":
            for color in ("white", "black"):
                player = event.get(color, {})
                reduced[color[0] + "id"] = f"{player.get('name', color)}: {player.get('rating', 0)}"
        return reduced

    if event_type == "chatLine":
        text = event.get("text", "")
        return {"type": "chatLine", "text": text[:200] + ("..." if len(text) > 200 else ""), "id": gid}

    return {**event, "id": gid}


def reduce_response_event(dat):
    """
    Reduce/compact event stream messages into a smaller dict.

    Supports gameStart/gameFinish and challenge-related event types.
    """
    reduced_data = dat

    if dat.get("type") == "gameStart":
        reduced_data = None # we want to skip already running games
        if dat.get("game", {}).get("lastMove", "") == "":
            reduced_data = {
                "type": dat.get("type", ""),
                "gameId": dat.get("game", {}).get("gameId", ""),
                "color": dat.get("game", {}).get("color", ""),
                "isMyTurn": dat.get("game", {}).get("isMyTurn", False),
                "lastMove": dat.get("game", {}).get("lastMove", ""),
                "opponent": "{}: {}".format(
                    dat.get("game", {}).get("opponent", {}).get("username", "player"),
                    dat.get("game", {}).get("opponent", {}).get("rating", 0),
                ),
                "rated": dat.get("game", {}).get("rated", False),
                "speed": dat.get("game", {}).get("speed", ""),
                "secondsLeft": dat.get("game", {}).get("secondsLeft", 0),
            }
    elif dat.get("type") == "gameFinish":
            reduced_data = {
                "type": dat.get("type", ""),
                "gameId": dat.get("game", {}).get("gameId", ""),
                "color": dat.get("game", {}).get("color", ""),
                "isMyTurn": dat.get("game", {}).get("isMyTurn", False),
                "lastMove": dat.get("game", {}).get("lastMove", ""),
                "opponent": "{}: {}".format(
                    dat.get("game", {}).get("opponent", {}).get("username", "player"),
                    dat.get("game", {}).get("opponent", {}).get("rating", 0),
                ),
                "rated": dat.get("game", {}).get("rated", False),
                "speed": dat.get("game", {}).get("speed", ""),
                "status": dat.get("game", {}).get("status", {}).get("name", ""),
                "win": {"white": "1-0", "black": "0-1"}.get(dat.get("game", {}).get("winner", ""), ""),
            }
    elif dat.get("type") == "challenge":
            challenge = dat.get("challenge", {})
            if challenge.get("direction") == "out":
                return None
            reduced_data  = {
                "type": dat.get("type", ""),
                "gameId": challenge.get("id", ""),
                "variant": challenge.get("variant", {}).get("key", ""),
                "opponent": "{}: {}".format(
                    challenge.get("challenger", {}).get("name", ""),
                    challenge.get("challenger", {}).get("rating", ""),
                ),
                "rated": challenge.get("rated", True),
                "time_control": challenge.get("timeControl", {}).get("show", ""),
                "color": challenge.get("color", "")
            }
    elif dat.get("type") in {"challengeCanceled", "challengeDeclined"}:
            reduced_data = {
                "type": dat.get("type", ""),
                "id": dat.get("challenge", {}).get("id", ""),
                "status": dat.get("challenge", {}).get("status", ""),
            }
    else:
        reduced_data = {
                "type": "unknown: {}".format(dat.get("type", "")),
                "id": "",
                "status": "Warning: Unhandled event type",
            }

    return reduced_data

def getAccountInfoMain(lichess_client, self_log=default_log):
    """
    Fetch account info and return a compact JSON string used by the UI/consumer.
    """
    account_info = lichess_client.account.get()
    if self_log:
        self_log("getAccountInfoMain: " + account_info["username"])
    data = {
        "type": "accountInfoMain",
        "name": account_info["username"],
        "blitz": account_info["perfs"]["blitz"]["rating"],
        "rapid": account_info["perfs"]["rapid"]["rating"],
        "classical": account_info["perfs"]["classical"]["rating"],
    }
    return json.dumps(data)


def abortRunningGames(lichess_client, self_log=default_log):
    """
    Abort all ongoing games for the authenticated account (best-effort).
    """
    my_games = lichess_client.games.get_ongoing()
    if len(my_games) > 0:
        if self_log:
            self_log(f"Number of running games: {len(my_games)}")
        for game in my_games:
            if self_log:
                self_log("Aborting: " + game["gameId"])
            lichess_client.board.abort_game(game_id=game["gameId"])

def createGame(json_data, lichess_client, lichess_client_opponent, self_log=default_log):
    """Return whether a public seek, direct challenge or AI game was created."""
    opponent = json_data.get("opponentname")
    response = {
        "type": "createdGameId",
        "request_id": json_data.get("request_id", ""),
        "status": "failed",
        "id": "idle",
        "error": "Failed to create game",
    }
    if not opponent:
        response["error"] = "No opponent name provided"
        return json.dumps(response)

    color = json_data.get("color", "random")
    increment = json_data.get("increment", 0)
    rated = json_data.get("rated", False)
    try:
        if opponent == "random":
            lichess_client.board.seek(
                time=json_data.get("time_m", 15),
                increment=increment,
                rated=rated,
                color=color,
            )
            response.update(kind="seek", id="seek", status="success", error="")
        else:
            username, level = parse_username_string(opponent)
            options = {
                "clock_limit": json_data.get("time_s", 600),
                "clock_increment": increment,
                "color": color,
                "variant": "standard",
            }
            if level:
                game = lichess_client.challenges.create_ai(level=level, **options)
                resource_id = game.get("id", "")
                kind = "game"
            else:
                challenge = lichess_client.challenges.create(username=username, rated=rated, **options)
                resource_id = challenge.get("id", "")
                kind = "challenge"
            if isinstance(resource_id, str) and len(resource_id) == 8:
                response.update(kind=kind, id=resource_id, status="success", error="")
                # A failed auto-accept still leaves the successfully created challenge pending.
                if kind == "challenge" and json_data.get("otb") == "yes" and lichess_client_opponent is not None:
                    try:
                        lichess_client_opponent.challenges.accept(resource_id)
                    except Exception as error:
                        self_log(f"Automatic accept failed ({type(error).__name__})", level="WARNING")
                        response["error"] = "Challenge sent. Automatic accept failed."
    except Exception as error:
        self_log(f"Create game failed ({type(error).__name__})", level="WARNING")
    return json.dumps(response)


def withdrawTournament(json_data, lichess_client, self_log=default_log):
    """Withdraw from an arena tournament by id."""
    lichess_client.tournaments.withdraw_arena(json_data["id"])


def joinTournamentByName(json_data, lichess_client, self_log=default_log):
    """
    Join an official Lichess arena tournament by matching name and clock settings.

    Returns a JSON string with join status and the time until start (minutes).
    """

    all_tournaments = lichess_client.tournaments.get()

    starts_in = "-"
    tournament_id = ""
    for tournament in all_tournaments[json_data.get("tournamentStatus")]:
        if self_log:
            self_log("Tournament: " + tournament["fullName"])
        if (
            tournament["fullName"] == json_data.get("tournamentName")
            and tournament["createdBy"] == "lichess"
            and tournament["system"] == "arena"
            and tournament["clock"]["limit"] == json_data.get("limit")
            and tournament["clock"]["increment"] == json_data.get("increment")
        ):
            difference_minutes = (tournament["startsAt"] - datetime.now(timezone.utc)).total_seconds() / 60
            tournament_id = tournament["id"]
            starts_in = f"{difference_minutes:.2f}min"
            break

    if len(tournament_id) == 8:
        if self_log:
            self_log("Joining arena tournament: " + tournament_id)
        lichess_client.tournaments.join_arena(
            tournament_id=tournament_id, should_pair_immediately=True
        )
        data = {
            "type": "tournamentJoinedByName",
            "id": tournament_id,
            "starts_in": starts_in,
            "status": "success",
        }
    else:
        data = {
            "type": "tournamentJoinedByName",
            "id": tournament_id,
            "starts_in": "-",
            "status": "failed",
        }

    return json.dumps(data)

def joinTournamentById(json_data, lichess_client, self_log=default_log):
    """
    Join an arena tournament by its id.

    Returns a JSON string with join status.
    """
    tournament_id = json_data.get("id")
    if len(tournament_id) == 8:
        lichess_client.tournaments.join_arena(
            tournament_id=tournament_id, should_pair_immediately=True
        )
        data = {
            "type": "tournamentJoinedById",
            "id": tournament_id,
            "starts_in": "-",
            "status": "success",
        }
    else:
        data = {
            "type": "tournamentJoinedByName",
            "id": tournament_id,
            "starts_in": "-",
            "status": "failed",
        }

    return json.dumps(data)

def acceptChallenge(json_data, lichess_client, self_log=default_log):
    """A completed API call indicates success even when Berserk returns None."""
    challenge_id = json_data.get("id")
    response = {"type": "acceptChallenge", "id": challenge_id, "status": "failed"}
    if isinstance(challenge_id, str) and len(challenge_id) == 8:
        try:
            lichess_client.challenges.accept(challenge_id=challenge_id)
        except Exception as error:
            self_log(f"Accept challenge failed ({type(error).__name__})", level="WARNING")
        else:
            response["status"] = "success"
    return json.dumps(response)


def abort(lichess_client, current_game_id, self_log=default_log):
    """
    Abort the current game by id.
    """
    lichess_client.board.abort_game(game_id=current_game_id)


def resign(lichess_client, current_game_id, self_log=default_log):
    """
    Resign the current game by id.
    """
    lichess_client.board.resign_game(game_id=current_game_id)


def claimVictory(lichess_client, current_game_id, self_log=default_log):
    """
    Claim victory for the current game by id (when claimable).
    """
    lichess_client.board.claim_victory(game_id=current_game_id)


def makeMove(json_data, lichess_client, current_game_id, self_log=default_log):
    """
    Play a move for the current game using UCI notation from `json_data['move']`.
    """
    if self_log:
        self_log("Move: " + json_data.get("move"))
    lichess_client.board.make_move(
        game_id=current_game_id, move=json_data.get("move")
    )


def draw(json_data, lichess_client, current_game_id, self_log=default_log):
    """
    Accept or decline a draw offer based on `json_data['parameter']`.
    """
    lichess_client.board.handle_draw_offer(
        game_id=current_game_id, accept=json_data.get("parameter")
    )


def takeback(json_data, lichess_client, current_game_id, self_log=default_log):
    """
    Accept or decline a takeback offer based on `json_data['parameter']`.
    """
    accepted = json_data.get("parameter")
    if isinstance(accepted, str):
        accepted = {"yes": True, "no": False}.get(accepted.strip().lower())
    if not isinstance(accepted, bool):
        raise ValueError("Invalid takeback decision")
    lichess_client.board.handle_takeback_offer(game_id=current_game_id, accept=accepted)



def writeChatMessage(json_data, lichess_client, current_game_id, self_log=default_log):
    """
    Post a chat message in the current game using `json_data['text']`.
    """
    lichess_client.board.post_message(
        game_id=current_game_id, text=json_data.get("text")
    )

def makeMoveOpponent(json_data, lichess_client, current_game_id, self_log=default_log):
    """
    Play a move as the opponent client (same API call, separate log message).
    """
    if self_log:
        self_log("Opponents move: " + json_data.get("move"))
    lichess_client.board.make_move(
        game_id=current_game_id, move=json_data.get("move")
    )

def resignOpponent(lichess_client, current_game_id, self_log=default_log):
    """
    Resign the current game as the opponent client.
    """
    lichess_client.board.resign_game(game_id=current_game_id)

def drawOpponent(json_data, lichess_client, current_game_id, self_log=default_log):
    """
    Accept or decline a draw offer as the opponent client.
    """
    lichess_client.board.handle_draw_offer(
        game_id=current_game_id, accept=json_data.get("parameter")
    )

def write_into_chat(json_data, lichess_client, current_game_id, spectator=False, self_log=default_log):
    """
    Write a message into a given chat room ('player' or 'spectator') for a game.
    """
    lichess_client.board.post_message(game_id=current_game_id, spectator=spectator, text=json_data.get("text"))
