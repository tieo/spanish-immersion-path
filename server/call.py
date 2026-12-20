"""Private Talk service. Serve on a Unix socket behind the app's authenticated proxy.

Only this process needs a subscription sign-in. The learner database and Anki
collection stay with the main app. No microphone audio is written to the database.
"""

import asyncio
import json
import logging
import os
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit

from starlette.applications import Starlette
from starlette.responses import FileResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocketDisconnect

from . import coach, reports

if os.environ.get("SIP_ENVIRONMENT"):
    reports.init()

log = logging.getLogger(__name__)


class Sounds:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("""create table if not exists sounds (
            language text, heard text, target text, phrase text, cue text,
            occurrences integer default 1, focus integer default 0,
            primary key(language,heard,target))""")

    def record(self, language, result):
        with self.db:
            self.db.execute("""insert into sounds(language,heard,target,phrase,cue)
                values (:language,:heard,:target,:phrase,:cue)
                on conflict(language,heard,target) do update set
                occurrences=occurrences+1, phrase=excluded.phrase, cue=excluded.cue""",
                dict(language=language, **result))

    def history(self, language):
        return [dict(row) for row in self.db.execute(
            """select rowid as id, heard,target,phrase,cue,focus,occurrences from sounds
               where language=? order by focus desc, occurrences desc, rowid desc""", (language,))]

    def focus(self, language, key, enabled):
        with self.db:
            if not self.db.execute("update sounds set focus=? where language=? and rowid=?",
                                   (int(enabled), language, key)).rowcount:
                raise ValueError("unknown exercise")


async def monitor(client):
    while True:
        event = await client.read()
        if event.get("method") == "thread/realtime/closed":
            return


async def converse(ws, sounds, language, offer):
    history = sounds.history(language)
    selected = offer.get("practice")
    exercises = [x for x in history if (x["id"] == selected if selected else x["focus"])]
    focus = [{k: x[k] for k in coach.FIELDS} for x in exercises]
    if not focus:
        focus = [{k: x[k] for k in coach.FIELDS} for x in history if x["occurrences"] > 1][:3]
    async with coach.session() as client:
        async with asyncio.timeout(25):
            answer = await client.connect(language, focus, offer["sdp"])
        await ws.send_json({"answer": answer})
        context = json.dumps(focus, ensure_ascii=False)
        async with asyncio.timeout(20):
            if await ws.receive_text() != "ready":
                raise ValueError("media channel unavailable")
        if selected and focus:
            await client.cue("Start this exercise now. Say the target, then invite a retry: " + context)
        last = 0

        async def check(number, pcm):
            nonlocal context
            try:
                result = await coach.judge(language, pcm, context)
            except Exception as error:
                log.error("Pronunciation check failed (%s)", type(error).__name__)
                await ws.send_json({"unavailable": True, "turn": number})
                return
            if number != last:
                return
            if not result:
                await ws.send_json({"turn": number, "checked": True})
            else:
                context = json.dumps(result, ensure_ascii=False)
                sounds.record(language, result)
                await ws.send_json({"turn": number, "correction": result, "history": sounds.history(language)})
                await client.cue("Verified coaching cue. Demonstrate and invite a retry now. "
                                 + json.dumps(result, ensure_ascii=False))

        async with asyncio.TaskGroup() as group:
            reader = group.create_task(monitor(client))
            pending = None
            while True:
                incoming = group.create_task(ws.receive())
                done, _ = await asyncio.wait([incoming, reader], return_when=asyncio.FIRST_COMPLETED)
                if reader in done or incoming.result()["type"] == "websocket.disconnect":
                    incoming.cancel()
                    reader.cancel()
                    if pending:
                        pending.cancel()
                    return
                message = incoming.result()
                pcm = message.get("bytes")
                if pcm is not None:
                    if not 3200 <= len(pcm) <= 640000 or len(pcm) % 2:
                        raise ValueError("bad audio")
                    if not last or pending is not None:
                        raise ValueError("unexpected speech sample")
                    pending = group.create_task(check(last, pcm))
                elif message["text"] in ("slow", "normal"):
                    await client.cue("Repeat your last phrase slowly, then keep speaking slowly."
                                     if message["text"] == "slow" else "Resume normal speaking speed.")
                elif message["text"] in ("mute", "onset", "retry"):
                    if message["text"] == "onset":
                        last += 1
                    if pending:
                        pending.cancel()
                        pending = None
                    if message["text"] == "retry":
                        await client.cue("Pause for the learner to repeat the previous phrase now.")
                else:
                    raise ValueError("unknown control")


active = asyncio.Lock()


async def talk(ws):
    origin = urlsplit(ws.headers.get("origin", ""))
    if origin.netloc != ws.headers.get("host") or origin.scheme != ("https" if ws.url.scheme == "wss" else "http"):
        await ws.close()
        return
    await ws.accept()
    db = Sounds(Path(os.environ["SIP_STATE"]) / "speech.db")
    try:
        lang = ws.path_params["language"]
        if lang not in coach.LANGUAGES:
            await ws.close(1008)
            return
        await ws.send_json({"history": db.history(lang)})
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


def asset(filename):
    def serve(request):
        return FileResponse(Path(__file__).parent / "static" / filename)
    return serve


app = Starlette(routes=[
    WebSocketRoute("/api/voice/{language}", talk),
    Route("/talk-test/", asset("index.html")),
    *(Route("/static/" + name, asset(name)) for name in ("talk.js", "capture.js", "talk.css")),
])
