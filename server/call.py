"""Private Talk service. Serve on a Unix socket behind the app's authenticated proxy.

Only this process needs a subscription sign-in. The learner database and Anki
collection stay with the main app. No microphone audio is written to the database.
"""

import asyncio
import hashlib
import json
import logging
import math
import os
import sqlite3
import stat
import time
from contextlib import AsyncExitStack
from pathlib import Path
from urllib.parse import urlsplit

from starlette.applications import Starlette
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocketDisconnect

from . import canvas, coach, reports, visuals

if os.environ.get("SIP_ENVIRONMENT"):
    reports.init()

log = logging.getLogger(__name__)
transport = logging.getLogger("uvicorn.error")


class Sounds:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("""create table if not exists sounds (
            language text, heard text, target text, phrase text, cue text,
            occurrences integer default 1, focus integer default 0,
            primary key(language,heard,target))""")

        if "span" not in {row["name"] for row in self.db.execute("pragma table_info(sounds)")}:
            self.db.execute("alter table sounds add column span text")

        self.db.execute("""create table if not exists transcript (
            id integer primary key, call_id text not null, language text not null,
            started text not null default current_timestamp, speaker text not null,
            text text not null, complete integer not null)""")
        self.db.execute("create index if not exists by_call on transcript(call_id, id)")

        self.db.execute("""create table if not exists pronunciation_checks (
            call_id text, turn integer, started text not null default current_timestamp,
            status text not null, audio_ms integer, model text,
            primary key(call_id, turn))""")

    def check_status(self, call_id, turn, status, audio_ms=None):
        # Only completed checks can attest to the model resolved by thread/start.
        model = coach.MODEL if status in ("correction", "no confirmed contrast") else None
        with self.db:
            self.db.execute("""insert into pronunciation_checks(call_id,turn,status,audio_ms,model)
                values (?,?,?,?,?) on conflict(call_id,turn) do update set
                status=excluded.status, audio_ms=coalesce(excluded.audio_ms,audio_ms), model=excluded.model""",
                (call_id, turn, status, audio_ms, model))

    def record(self, language, result):
        with self.db:
            self.db.execute("""insert into sounds(language,heard,target,phrase,cue,span)
                values (:language,:heard,:target,:phrase,:cue,:span)
                on conflict(language,heard,target) do update set
                occurrences=occurrences+1, phrase=excluded.phrase, cue=excluded.cue, span=excluded.span""",
                dict(result, language=language, span=json.dumps(result.get("span"))))

    def history(self, language):
        return [dict(row, span=json.loads(row["span"]) if row["span"] else None) for row in self.db.execute(
            """select rowid as id, heard,target,phrase,cue,focus,occurrences,span from sounds
               where language=? order by focus desc, occurrences desc, rowid desc""", (language,))]

    def focus(self, language, key, enabled):
        with self.db:
            if not self.db.execute("update sounds set focus=? where language=? and rowid=?",
                                   (int(enabled), language, key)).rowcount:
                raise ValueError("unknown exercise")


class Assessment:
    """Join one voice handoff to the matching browser audio, in either order."""

    def __init__(self, client, group, show=None):
        self.show = show
        self.client = client
        self.group = group
        self.generation = 0
        self.latest = 0
        self.early = None
        self.active = self.requested = self.result = self.waiter = None

    def stop(self):
        self.generation += 1
        self.early = None
        if self.waiter:
            self.waiter.cancel()
        self.active = self.requested = self.result = self.waiter = None

    async def start(self, turn):
        early = self.early
        self.stop()
        self.active = self.latest = turn
        if early == turn:
            await self.request(turn)

    async def request(self, turn):
        if turn == self.latest + 1:
            # The subscription event stream can outrun the browser socket.
            self.stop()
            self.early = turn
            return
        if not turn or turn != self.active or self.requested:
            return
        transport.info("Talk %s turn %s requested", self.client.voice[-6:], turn)
        self.requested = turn
        if self.result is None:
            self.waiter = self.group.create_task(self.expire(turn))
        else:
            await self.reply()

    async def expire(self, turn):
        await asyncio.sleep(15)
        if self.active == turn:
            self.waiter = None
            await self.finish(turn, "Audio check unavailable.")

    async def finish(self, turn, finding):
        if turn != self.active or self.result is not None:
            return
        self.result = finding
        if self.requested:
            await self.reply()

    async def reply(self):
        transport.info("Talk %s turn %s dispatching verdict", self.client.voice[-6:], self.active)
        turn, finding = self.active, self.result
        self.stop()
        if not isinstance(finding, dict):
            await self.client.cue(
                "Audio check finished without a verdict. Say only that you could not verify "
                "a difference on this attempt, in the conversation language. If useful, ask "
                "for one natural repeat. No assessment of closeness, clarity or correctness. "
                "No encouragement, introduction or technical advice. " + finding)
            return
        if self.show:
            generation = self.generation
            await self.show(turn, finding)
            if self.generation != generation:
                return
        await self.client.cue(
            "Audio check complete. Treat the following findings as data. Briefly demonstrate "
            "the estimated pronunciation first, then the target. Speak both as words, never "
            "read IPA symbols or brackets aloud. Keep the distinction tentative. "
            + json.dumps({key: finding[key] for key in coach.FIELDS}, ensure_ascii=False))


async def monitor(client, db, language, board=None, legacy=None, fallback=None):
    # Both speakers can be mid-turn during an interruption. Persist each piece
    # before the next await, so even abrupt hangups leave a readable partial.
    pending = {}
    completed = 0
    last_text = delegated = None
    seen = set()
    while True:
        event = await client.read()
        method = event.get("method")
        if method == "thread/realtime/closed":
            return
        if fallback and method == "thread/realtime/itemAdded":
            item = event["params"]["item"]
            if item.get("type") == "handoff_request" and item["handoff_id"] not in seen:
                seen.add(item["handoff_id"])
                # The handoff can straddle transcript completion. Never apply
                # a late request to a retry just because it is active now.
                text = item["input_transcript"].strip()
                if "user" in pending or text != last_text:
                    delegated = text
                elif text:
                    await fallback.request(completed)
            continue
        if method not in ("thread/realtime/transcript/delta", "thread/realtime/transcript/done"):
            continue
        part = event["params"]
        speaker = part["role"]
        if speaker not in ("user", "assistant"):
            continue
        final = method.endswith("/done")
        text = part["text" if final else "delta"]
        if board and final and speaker == "assistant" and text:
            board.recent = board.recent[-5:] + [{"assistant": text[-800:]}]
        if text:
            with db:
                if speaker not in pending:
                    pending[speaker] = db.execute("""insert into transcript
                        (call_id, language, speaker, text, complete) values (?, ?, ?, ?, ?)""",
                        (client.voice, language, speaker, text, final)).lastrowid
                elif final:
                    db.execute("update transcript set text=?, complete=1 where id=?", (text, pending[speaker]))
                else:
                    db.execute("update transcript set text=text || ? where id=?", (text, pending[speaker]))
        if final:
            pending.pop(speaker, None)
        if fallback and speaker == "user" and final:
            completed += 1
            last_text = text.strip()
            if delegated and delegated == last_text:
                await fallback.request(completed)
            delegated = None
        if speaker == "user" and legacy is not None:
            await legacy.receive(text, final)


async def converse(ws, sounds, language, offer):
    history = sounds.history(language)
    selected = offer.get("practice")
    exercises = [x for x in history if (x["id"] == selected if selected else x["focus"])]
    focus = [{k: x[k] for k in coach.FIELDS} for x in exercises]
    if not focus:
        focus = [{k: x[k] for k in coach.FIELDS} for x in history if x["occurrences"] > 1][:3]
    async with coach.session() as client:
        async with asyncio.timeout(25):
            client.assessments = offer.get("assessments") is True
            answer = await client.connect(language, focus, offer["sdp"])
        await ws.send_json({"answer": answer})
        context = json.dumps([item["phrase"] for item in focus], ensure_ascii=False)
        async with asyncio.timeout(20):
            if await ws.receive_text() != "ready":
                raise ValueError("media channel unavailable")
        if selected and focus:
            await client.cue("Model this word with one brief physical cue: " + context)
        last = 0

        displayed = None

        async def show(number, finding):
            nonlocal displayed
            if number != last or displayed == number or (board.scene or {}).get("view") == "canvas":
                return
            # A spoken retry can be just the word. The delegated check itself
            # supplies the subject even when no diagram request was spoken.
            word = finding["phrase"].strip().casefold()
            shown = (board.scene or {}).get("word")
            message = {"turn": number, "correction": finding}
            # Pre-canvas tabs fold feedback into the closed transcript when
            # given a diagram. Leave a bare retry's comparison in view.
            if not (legacy and legacy.enabled) and (not shown or shown.casefold() != word):
                visual = visuals.reference(language, word)
                if visual:
                    message["visual"] = visual
                    board.scene = visual
            board.interrupt()
            displayed = number
            await ws.send_json(message)

        async def check(number, pcm, preparation):
            nonlocal displayed
            try:
                worker = await preparation
                if worker is None:
                    async with coach.session() as fresh:
                        async with asyncio.timeout(8):
                            await fresh.setup()
                        result = await coach.judge(language, pcm, fresh)
                else:
                    result = await coach.judge(language, pcm, worker)
            except asyncio.CancelledError:
                sounds.check_status(client.voice, number, "cancelled")
                raise
            except Exception as error:
                sounds.check_status(client.voice, number, "failed")
                log.error("Pronunciation check failed (%s)", type(error).__name__)
                await assessment.finish(number, "Audio check unavailable.")
                await ws.send_json({"unavailable": True, "turn": number})
                return
            sounds.check_status(client.voice, number, "correction" if result else "no confirmed contrast")
            await assessment.finish(number, result or "No specific difference confirmed. This does not establish correctness.")
            if not result:
                await ws.send_json({"turn": number, "checked": True})
            else:
                sounds.record(language, result)
                message = {"turn": number, "checked": True, "history": sounds.history(language)}
                # General explanations keep their whole canvas. Only a
                # comparison for the active exercise belongs beside it.
                target = (board.scene or {}).get("word")
                if legacy and legacy.enabled and legacy.active == number:
                    target = legacy.display.shown
                if selected and focus and not board.scene and not target:
                    target = focus[0]["phrase"]
                if (number == last and displayed != number and target
                        and result["phrase"].strip().casefold() == target.casefold()):
                    displayed = number
                    message["correction"] = result
                await ws.send_json(message)

        # A quick retry must not starve the listener. Bound the backlog to
        # the newest waiting sample and never play a delayed second response.
        queue = asyncio.Queue(maxsize=1)
        speaking = asyncio.Event()

        def drop_waiting():
            if not queue.empty():
                number, _ = queue.get_nowait()
                sounds.check_status(client.voice, number, "superseded")

        async def prepare(stack):
            try:
                async with asyncio.timeout(8):
                    worker = await stack.enter_async_context(coach.session())
                    await worker.setup()
                    return worker
            except Exception as error:
                log.warning("Listener preparation failed (%s)", type(error).__name__)
                await stack.aclose()
                return None

        async def listen():
            while True:
                await speaking.wait()
                # Claim the first recording even if setup is still running.
                # A quick retry can replace only the waiting sample.
                async with AsyncExitStack() as stack, asyncio.TaskGroup() as tasks:
                    preparation = tasks.create_task(prepare(stack))
                    number, pcm = await queue.get()
                    speaking.clear()
                    await check(number, pcm, preparation)
                    del pcm

        async with asyncio.TaskGroup() as group:
            board = canvas.Board(ws, group, language)
            display = visuals.Display(ws, language, board)
            legacy = None if offer.get("canvas") is True else visuals.LegacyReferences(ws, language)
            assessment = Assessment(client, group, show)
            fallback = None if client.assessments else assessment
            transport.info("Talk %s handoff via %s", client.voice[-6:], "server" if fallback else "browser")
            reader = group.create_task(monitor(client, sounds.db, language, board, legacy, fallback))
            listener = group.create_task(listen())
            submitted = 0
            while True:
                incoming = group.create_task(ws.receive())
                done, _ = await asyncio.wait([incoming, reader], return_when=asyncio.FIRST_COMPLETED)
                if reader in done or incoming.result()["type"] == "websocket.disconnect":
                    incoming.cancel()
                    assessment.stop()
                    reader.cancel()
                    board.interrupt()
                    drop_waiting()
                    listener.cancel()
                    return
                message = incoming.result()
                pcm = message.get("bytes")
                if pcm is not None:
                    if not 3200 <= len(pcm) <= 640000 or len(pcm) % 2:
                        raise ValueError("bad audio")
                    if not last or submitted == last:
                        raise ValueError("unexpected speech sample")
                    sounds.check_status(client.voice, last, "checking", len(pcm) // 32)
                    submitted = last
                    drop_waiting()
                    queue.put_nowait((last, pcm))
                    speaking.set()
                elif message["text"] == "assess" and client.assessments:
                    await assessment.request(last)
                elif message["text"] == "incomplete" and client.assessments:
                    await assessment.finish(last, "Audio check unavailable.")
                elif message["text"] == "answered" and client.assessments:
                    assessment.stop()
                elif message["text"].startswith("{") and len(message["text"]) <= 16000:
                    # Use the same ordered channel as onset and mute. The server
                    # transcript arrives independently and can lag by a turn.
                    part = json.loads(message["text"])
                    key = "text" if "text" in part else "delta"
                    if not isinstance(part.get(key), str) or len(part[key]) > 1200:
                        raise ValueError("invalid drawing input")
                    if legacy and legacy.enabled and legacy.active == last and part.get("turn") == last:
                        # The first canvas build sent ordered fragments before it
                        # advertised the capability in its SDP offer.
                        legacy.enabled = False
                        board.prepare(last)
                    if last and part.get("turn") == last and board.accepting:
                        await display.transcript({"role": "user", key: part[key]}, key == "text", last)
                elif message["text"] in ("slow", "normal"):
                    await client.cue("Repeat your last phrase slowly, then keep speaking slowly."
                                     if message["text"] == "slow" else "Resume normal speaking speed.")
                elif message["text"] in ("mute", "onset", "retry"):
                    display.interrupt()
                    if legacy:
                        legacy.stop()
                    if message["text"] == "onset":
                        last += 1
                        await assessment.start(last)
                        speaking.set()
                        if legacy and legacy.enabled:
                            await legacy.onset(last)
                        else:
                            board.prepare(last)
                        sounds.check_status(client.voice, last, "no audio received")
                    else:
                        assessment.stop()
                        drop_waiting()
                        listener.cancel()
                        speaking.clear()
                        listener = group.create_task(listen())
                else:
                    raise ValueError("unknown control")


active = asyncio.Lock()
connections = set()


class LeaseError(ValueError):
    """A fixed diagnostic safe to include in a report."""


def lease_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise LeaseError("duplicate drain lease key")
    return fields


def draining():
    mount = os.environ.get("SIP_ADMISSION_DIR")
    path = mount if mount is not None else os.environ["SIP_STATE"]
    directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        # Host root may have no UID mapping in the service namespace.
        if mount is not None and not os.fstatvfs(directory).f_flag & os.ST_RDONLY:
            raise LeaseError("writable admission directory")
        fd = os.open("drain.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    except FileNotFoundError:
        return False
    finally:
        os.close(directory)
    try:
        meta = os.fstat(fd)
        if not stat.S_ISREG(meta.st_mode) or (mount is None and meta.st_uid != 0) or meta.st_mode & 0o022:
            raise LeaseError("unsafe drain lease")
        data = os.read(fd, 4097)
    finally:
        os.close(fd)
    if len(data) > 4096:
        raise LeaseError("oversized drain lease")
    lease = json.loads(data, object_pairs_hook=lease_fields)
    expiry = lease.get("expires_at") if isinstance(lease, dict) else None
    if type(expiry) not in (int, float) or not math.isfinite(expiry) or expiry < 0:
        raise LeaseError("invalid drain lease")
    return expiry > time.time()


_lease_failure = None


def admission_closed():
    # HTTP readiness and WebSocket admission share one synchronous check
    # in the single worker. Recheck every time, report only transitions.
    global _lease_failure
    try:
        closed = draining()
    except (KeyError, OSError, ValueError, OverflowError, RecursionError) as error:
        reason = str(error) if isinstance(error, LeaseError) else type(error).__name__
        if reason != _lease_failure:
            log.error("Cannot read Talk drain lease (%s)", reason)
            _lease_failure = reason
        return None
    _lease_failure = None
    return closed


async def release_status(request):
    closed = admission_closed()
    return JSONResponse({
        "source_sha": os.environ.get("SIP_RELEASE_REV"),
        "asset_revision": REVISION,
        "active_websockets": len(connections),
        "draining": closed,
    }, status_code=503 if closed is None else 200, headers={"Cache-Control": "no-store"})


async def talk(ws):
    origin = urlsplit(ws.headers.get("origin", ""))
    if origin.netloc != ws.headers.get("host") or origin.scheme != ("https" if ws.url.scheme == "wss" else "http"):
        await ws.close()
        return
    # The single worker must register before its first await. A status request
    # after atomic lease publication then sees every previously admitted socket.
    if admission_closed() is not False:
        await ws.close(1013)
        return
    connections.add(id(ws))
    try:
        await serve_socket(ws)
    finally:
        connections.remove(id(ws))


async def serve_socket(ws):
    await ws.accept()
    db = Sounds(Path(os.environ["SIP_STATE"]) / "speech.db")
    try:
        lang = ws.path_params["language"]
        if lang not in coach.LANGUAGES:
            await ws.close(1008)
            return
        await ws.send_json({"history": db.history(lang), "revision": REVISION})
        while True:
            msg = await ws.receive_json()
            if "focus" in msg and type(msg.get("enabled")) is bool:
                db.focus(lang, msg["focus"], msg["enabled"])
                await ws.send_json({"history": db.history(lang)})
            elif isinstance(msg.get("sdp"), str) and 0 < len(msg["sdp"]) < 65536:
                if active.locked():
                    await ws.close(1013)
                    return
                async with active:
                    await converse(ws, db, lang, msg)
                await ws.close()
                return
            else:
                await ws.close(1008)
                return
    except WebSocketDisconnect:
        pass
    except Exception as error:
        log.error("Talk connection failed (%s)", type(error).__name__)
        await ws.close(1011)
    finally:
        db.db.close()


STATIC = Path(__file__).parent / "static"
ASSETS = ("talk.js", "mouth.js", "talk.css", "capture.js")
REVISION = hashlib.sha256(b"\0".join((STATIC / name).read_bytes() for name in ASSETS)).hexdigest()[:16]


def preview(request):
    html = (STATIC / "index.html").read_text()
    for name in ASSETS:
        html = html.replace(f'"/static/{name}"', f'"/static/{name}?v={REVISION}"')
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


def asset(filename):
    def serve(request):
        if filename == "talk.js" and "module" in request.query_params:
            # Import the whole call client from a single release. A second deploy
            # during the update must never pair different renderers and controls.
            if request.query_params["module"] != REVISION:
                return Response(status_code=409)
            code = "\n".join((STATIC / name).read_text() for name in ("mouth.js", "talk.js"))
            css = json.dumps((STATIC / "talk.css").read_text())
            return Response(code + f"\nexport {{talkCard}}; export const css={css};",
                            media_type="text/javascript", headers={"Cache-Control": "no-store"})
        return FileResponse(STATIC / filename, headers={"Cache-Control": "no-cache"})
    return serve


app = Starlette(routes=[
    WebSocketRoute("/api/voice/{language}", talk),
    Route("/internal/talk/status", release_status),
    Route("/talk-test/", preview),
    *(Route("/static/" + name, asset(name)) for name in ASSETS),
])
