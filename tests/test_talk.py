import base64
import io
import unittest
import wave

from server import coach
from server.call import Sounds


def confirmed(result):
    return coach.Check("confirmed", "contrast", "contrast", result)


class TalkTest(unittest.TestCase):
    def test_isolated_history(self):
        sounds = Sounds(":memory:")
        self.addCleanup(sounds.db.close)
        result = dict(phrase="accent", heard="like bed", target="like cat", cue="Open wider.")
        sounds.complete("a", 1, "en-US", confirmed(result))
        sounds.complete("a", 1, "en-US", confirmed(result))
        sounds.complete("a", 2, "en-US", confirmed(result))
        item, = sounds.history("en-US")
        self.assertEqual(item["occurrences"], 2)
        with self.assertRaises(ValueError):
            sounds.focus("es", item["id"], True)
        sounds.focus("en-US", item["id"], True)
        sounds.focus("en-US", item["id"], True)
        self.assertEqual(sounds.history("es"), [])
        self.assertEqual(sounds.history("en-US")[0]["focus"], 1)

    def test_pcm(self):
        data = bytes(range(256)) * 125
        audio = coach.audio_input(data)
        with wave.open(io.BytesIO(base64.b64decode(audio["url"].split(",")[1]))) as wav:
            self.assertEqual((wav.getframerate(), wav.getnchannels(), wav.getsampwidth()), (16000, 1, 2))
            self.assertEqual(wav.readframes(wav.getnframes()), data)
        for size in (0, 3198, 3201, 640002):
            with self.assertRaises(ValueError):
                coach.audio_input(bytes(size))

    def test_ipa_change_belongs_to_the_confirmed_syllable(self):
        contrast = dict(syllable=1, syllables=2, actual="ɛ", expected="æ")
        self.assertEqual(coach.aligned(dict(syllable=1, syllables=1, actual="e", expected="eɪ"), "bet", "beɪt"), [1,1])
        self.assertTrue(coach.aligned(contrast, "ˈɛk.sɛnt", "ˈæk.sɛnt"))
        self.assertFalse(coach.aligned(contrast, "ˈɛk.sɛnt", "ˈɛk.sænt"))
        self.assertFalse(coach.aligned(contrast, "ˈɛk.sɛnt", "ˈæk.sənt"))
        self.assertFalse(coach.aligned(contrast, "ˈɛk.sɛnt", "ˈæk"))
        self.assertFalse(coach.aligned(contrast, "ˈɛksɛnt", "ˈɛksænt"))

    def test_trill_control(self):
        contrast = dict(rhotic=True, phrase="Mi perro se llama Paco", heard="pero", target="perro", cue="Haz vibrar la lengua.")
        self.assertFalse(coach.supported("es", contrast))
        self.assertTrue(coach.supported("es", dict(rhotic=False, phrase="peso", heard="piso", target="peso", cue="Abre la boca.")))


class VoiceTest(unittest.IsolatedAsyncioTestCase):
    async def test_only_requested_current_audio_can_answer(self):
        import asyncio
        from unittest.mock import AsyncMock
        from server.call import Assessment

        client = AsyncMock()
        async with asyncio.TaskGroup() as group:
            check = Assessment(client, group)
            await check.start(1)
            await check.request(1)
            await check.request(1)
            client.cue.assert_not_awaited()
            contrast = dict(phrase="product", heard="PROH-duct", target="PRAH-duct", cue="Open your jaw.")
            await check.finish(1, contrast)
            await check.finish(1, contrast)
            await check.request(1)
            client.cue.assert_awaited_once()
            self.assertIn("PROH-duct", client.cue.await_args.args[0])
            await check.start(2)
            await check.request(2)
            await check.start(3)
            await check.finish(2, contrast)
            await check.finish(3, "No specific difference confirmed.")
            client.cue.assert_awaited_once()
            await check.request(3)
            self.assertEqual(client.cue.await_count, 2)
            self.assertNotIn("PROH-duct", client.cue.await_args.args[0])
            await check.start(4)
            await check.request(4)
            check.stop()
            await check.finish(4, contrast)
            self.assertEqual(client.cue.await_count, 2)

    async def test_parallel_checks_require_matching_sound_and_location(self):
        import json
        from unittest.mock import AsyncMock

        def answer(thread, data):
            return {"method":"item/completed", "params":{"threadId":thread,
                    "item":{"type":"agentMessage", "text":json.dumps(data)}}}

        def done(thread):
            return {"method":"turn/completed", "params":{"threadId":thread, "turn":{"status":"completed"}}}

        contrast = dict(outcome="contrast", phrase="accent", actual="ɛ", expected="æ", occurrence=2, syllable=1, syllables=2, rhotic=False)
        advice = dict(contrast, heard="ˈɛk.sɛnt", target="ˈæk.sɛnt", cue="Open wider.")
        uncertain = dict(outcome="uncertain", phrase="", actual="", expected="", occurrence=0, syllable=0, syllables=0, rhotic=False)
        for change in [{}, dict(phrase="other"), dict(actual="e"), dict(expected="a"),
                       dict(occurrence=1), dict(syllable=2), uncertain]:
            with self.subTest(change=change):
                worker = AsyncMock()
                worker.thread.side_effect = ["first", "blind"]
                events = iter([answer("blind", contrast | change), done("blind"),
                               done("blind"), answer("first", advice), done("first")])

                async def receive():
                    self.assertEqual(worker.send.await_count, 2)
                    return next(events)

                worker.read.side_effect = receive
                result = await coach.judge("en-US", bytes(6400), worker)
                self.assertEqual(result.finding, None if change else dict(phrase="accent", heard="[ˈɛk.sɛnt]", target="/ˈæk.sɛnt/", cue=advice["cue"], span=[1,6]))
                first, second = [c.kwargs for c in worker.send.await_args_list]
                self.assertNotEqual(first["threadId"], second["threadId"])
                self.assertEqual(first["input"], second["input"])
                self.assertEqual(first["input"][0]["text"], coach.LANGUAGES["en-US"])
                self.assertNotIn("cue", second["outputSchema"]["properties"])

    async def test_missing_listener_cannot_confirm(self):
        from unittest.mock import AsyncMock
        client = AsyncMock()
        client.thread.side_effect = ["one", "two"]
        client.read.return_value = {"method":"turn/completed", "params":{"threadId":"two", "turn":{"status":"failed"}}}
        with self.assertRaises(ConnectionError):
            await coach.judge("en-US", bytes(6400), client)

    async def test_wait_for_media(self):
        from contextlib import asynccontextmanager
        from unittest.mock import AsyncMock, patch
        from server.call import converse

        client = AsyncMock()
        client.connect.return_value = "answer"

        @asynccontextmanager
        async def fake_session():
            yield client

        sounds = Sounds(":memory:")
        self.addCleanup(sounds.db.close)
        sounds.complete("a", 1, "en-US", confirmed(dict(phrase="accent", heard="like bed", target="like cat", cue="Open wider.")))
        ws = AsyncMock()
        ws.receive_text.return_value = "not ready"
        with patch.object(coach, "session", fake_session):
            with self.assertRaises(ValueError):
                await converse(ws, sounds, "en-US", dict(sdp="offer", practice=1))
        client.cue.assert_not_awaited()
        self.assertEqual(client.connect.await_args.args[1][0]["heard"], "like bed")

    async def test_early_next_handoff_supersedes_pending_verdict(self):
        import asyncio
        from unittest.mock import AsyncMock
        from server.call import Assessment
        client = AsyncMock(voice="old")
        async with asyncio.TaskGroup() as group:
            check = Assessment(client, group)
            await check.start(1)
            await check.request(1)
            await check.request(2)
            await check.finish(1, "Late")
            client.cue.assert_not_awaited()
            await check.start(2)
            await check.finish(2, "Uncertain")
            client.cue.assert_awaited_once()

    async def test_server_handoff_matches_only_its_own_turn(self):
        from unittest.mock import AsyncMock
        from server.call import monitor
        sounds = Sounds(":memory:")
        self.addCleanup(sounds.db.close)
        done = {"method": "thread/realtime/transcript/done",
                "params": {"role": "user", "text": " One more time"}}
        request = {"method": "thread/realtime/itemAdded", "params": {"item": {
            "type": "handoff_request", "handoff_id": "one", "input_transcript": "One more time"}}}
        import asyncio
        from server.call import Assessment
        closed = {"method": "thread/realtime/closed"}
        for events in ([request, done], [done, request]):
            client = AsyncMock(voice="old")
            client.read.side_effect = [*events, request, closed]
            async with asyncio.TaskGroup() as group:
                fallback = Assessment(client, group)
                await monitor(client, sounds.db, "es", fallback=fallback)
                await fallback.start(1)
                await fallback.finish(1, "Uncertain")
                client.cue.assert_awaited_once()

        # The browser has started a repeat, but the voice stream is still
        # finishing its previous turn. A late handoff belongs to that turn.
        client = AsyncMock(voice="old")
        client.read.side_effect = [done, request, done, closed]
        async with asyncio.TaskGroup() as group:
            fallback = Assessment(client, group)
            await fallback.start(1)
            await fallback.start(2)
            await monitor(client, sounds.db, "es", fallback=fallback)
            await fallback.finish(2, "Uncertain")
            client.cue.assert_not_awaited()

    async def test_transcript_survives_disconnect(self):
        import sqlite3
        import tempfile
        from unittest.mock import AsyncMock
        from server.call import monitor
        with tempfile.TemporaryDirectory() as tmp:
            path = tmp + "/speech.db"
            sounds = Sounds(path)
            client = AsyncMock(voice="test-call")
            client.read.side_effect = [
                {"method": "thread/realtime/transcript/" + kind,
                 "params": {"role": role, "delta" if kind == "delta" else "text": text}}
                for kind, role, text in [
                    ("delta", "user", "Mi"), ("delta", "user", " gato"),
                    ("delta", "assistant", "¿Cómo"), ("done", "user", "Mi gato."),
                    ("done", "assistant", "¿Cómo se llama?"),
                    ("done", "user", "Paco."), ("delta", "assistant", "Qué boni")]]
            client.read.side_effect = [*client.read.side_effect, ConnectionError()]
            with self.assertRaises(ConnectionError):
                await monitor(client, sounds.db, "es")
            sounds.db.close()
            db = sqlite3.connect(path)
            self.addCleanup(db.close)
            self.assertEqual(db.execute("""select speaker, text, complete from transcript
                where language='es' and call_id='test-call' order by id""").fetchall(),
                [("user", "Mi gato.", 1), ("assistant", "¿Cómo se llama?", 1),
                 ("user", "Paco.", 1), ("assistant", "Qué boni", 0)])

    async def test_resolved_model_and_check_status(self):
        from unittest.mock import AsyncMock
        client = coach.Client(None)
        client.rpc = AsyncMock(return_value={"model": "unexpected", "thread": {"id": "test"}})
        with self.assertRaises(ConnectionError):
            await client.thread(coach.JUDGE)
        sounds = Sounds(":memory:")
        self.addCleanup(sounds.db.close)
        for status in ("no audio received", "checking", "cancelled"):
            sounds.check_status("test", 1, status, 1500 if status == "checking" else None)
        sounds.check_status("test", 2, "checking", 1700)
        sounds.complete("test", 2, "en-US", coach.Check("uncertain", "uncertain", "uncertain"))
        rows = sounds.db.execute("select status,audio_ms,model from pronunciation_checks order by turn")
        self.assertEqual(list(map(tuple,rows)), [
            ("cancelled", 1500, None), ("no confirmed contrast", 1700, coach.MODEL)])

    async def test_delayed_correction_updates_history_without_speaking_again(self):
        import asyncio
        from contextlib import asynccontextmanager
        from unittest.mock import AsyncMock, patch
        from server.call import converse

        client = AsyncMock(voice="one")
        client.connect.return_value = "answer"
        closed = asyncio.Event()
        client.read.side_effect = closed.wait
        ws = AsyncMock()
        ws.receive_text.return_value = "ready"
        incoming = asyncio.Queue()
        incoming.put_nowait({"type":"websocket.receive", "text":"onset"})
        async def prepared():
            # No complete sample exists until the worker has signed in.
            incoming.put_nowait({"type":"websocket.receive", "bytes":bytes(6400)})
        client.setup.side_effect = prepared
        ws.receive.side_effect = incoming.get

        async def sent(message):
            if message.get("history"):
                incoming.put_nowait({"type":"websocket.disconnect"})
        ws.send_json.side_effect = sent

        @asynccontextmanager
        async def session():
            yield client

        result = dict(phrase="accent", heard="like bed", target="like cat", cue="Open wider.")
        sounds = Sounds(":memory:")
        self.addCleanup(sounds.db.close)
        with patch.object(coach, "session", session), patch.object(coach, "judge", AsyncMock(return_value=confirmed(result))):
            await asyncio.wait_for(converse(ws, sounds, "en-US", dict(sdp="offer")), 2)
        client.setup.assert_awaited_once()
        self.assertEqual(sounds.history("en-US")[0]["phrase"], "accent")
        self.assertTrue(ws.send_json.await_args.args[0]["checked"])
        self.assertNotIn("correction", ws.send_json.await_args.args[0])
        client.cue.assert_not_awaited()

    async def test_cancel_during_comparison_suppresses_spoken_reply(self):
        import asyncio
        from unittest.mock import AsyncMock
        from server.call import Assessment

        async def show(turn, finding):
            check.stop()

        client = AsyncMock(voice="retry")
        async with asyncio.TaskGroup() as group:
            check = Assessment(client, group, show)
            await check.start(1)
            await check.finish(1, dict(phrase="product", heard="[oʊ]", target="/ɑ/", cue="Open."))
            await check.request(1)
            client.cue.assert_not_awaited()

    async def test_spoken_retry_shows_comparison_without_a_second_explicit_request(self):
        for modern in (False, True):
            with self.subTest(modern=modern):
                await self.replay_spoken_retry(modern)

    async def replay_spoken_retry(self, modern):
        import asyncio
        from contextlib import asynccontextmanager
        from unittest.mock import AsyncMock, patch
        from server import visuals
        from server.call import converse

        client = AsyncMock(voice="retry")
        client.connect.return_value = "answer"
        events, incoming = asyncio.Queue(), asyncio.Queue()
        client.read.side_effect = events.get
        ws = AsyncMock()
        ws.receive_text.return_value = "ready"
        ws.receive.side_effect = incoming.get
        sounds = Sounds(":memory:")
        self.addCleanup(sounds.db.close)
        result = dict(phrase="product", heard="[ˈpɹoʊ.dʌkt]", target="/ˈpɹɑ.dʌkt/",
                      span=[3, 5], cue="Open your jaw.")

        @asynccontextmanager
        async def session():
            yield client

        def attempt(text):
            incoming.put_nowait({"type": "websocket.receive", "text": "onset"})
            if modern:
                incoming.put_nowait({"type": "websocket.receive", "text": "assess"})
            events.put_nowait({"method": "thread/realtime/itemAdded", "params": {"item": {
                "type": "handoff_request", "handoff_id": text, "input_transcript": text}}})
            events.put_nowait({"method": "thread/realtime/transcript/done",
                               "params": {"role": "user", "text": text}})
            incoming.put_nowait({"type": "websocket.receive", "bytes": bytes(6400)})

        async def sent(message):
            if message.get("checked"):
                if message["turn"] == 1:
                    attempt("Product")
                else:
                    incoming.put_nowait({"type": "websocket.disconnect"})

        ws.send_json.side_effect = sent
        attempt("What do you think about my pronunciation of product")
        visuals.reference.cache_clear()
        self.addCleanup(visuals.reference.cache_clear)
        with patch("server.canvas.Board.run", AsyncMock()), patch.object(coach, "session", session), patch.dict(visuals.LEXICONS,
                {"en-US": "product\t/ˈpɹɑdʌkt/\n".encode()}), patch.object(
                    coach, "judge", AsyncMock(side_effect=[coach.Check("uncertain", "uncertain", "uncertain"), confirmed(result)])):
            offer = dict(sdp="offer", canvas=modern, assessments=modern)
            await asyncio.wait_for(converse(ws, sounds, "en-US", offer), 2)
        messages = [call.args[0] for call in ws.send_json.await_args_list]
        self.assertEqual([m["turn"] for m in messages if "visual" in m], [2] if modern else [1])
        self.assertEqual([(m["turn"], m["correction"]) for m in messages if "correction" in m],
                         [(2, result)])

    async def test_quick_retry_finishes_active_check_and_only_shows_latest(self):
        import asyncio
        from contextlib import asynccontextmanager
        from unittest.mock import AsyncMock, patch
        from server.call import converse

        client = AsyncMock(voice="retry")
        client.read.side_effect = asyncio.Event().wait
        ws = AsyncMock()
        ws.receive_text.return_value = "ready"
        incoming = asyncio.Queue()
        ws.receive.side_effect = incoming.get
        sounds = Sounds(":memory:")
        self.addCleanup(sounds.db.close)
        received = []
        third = asyncio.Event()

        def attempt(n):
            incoming.put_nowait({"type":"websocket.receive", "text":"onset"})
            incoming.put_nowait({"type":"websocket.receive", "bytes":bytes([n])*6400})

        @asynccontextmanager
        async def session():
            yield client

        async def setup():
            if client.setup.await_count == 1:
                attempt(2)
                attempt(3)
                await third.wait()
        client.setup.side_effect = setup
        samples = []

        async def judge(language, pcm, worker):
            samples.append(pcm[0])
            return confirmed(dict(phrase="accent", heard="like bed", target="like cat", cue="Open wider."))

        async def sent(message):
            if message.get("correction") or message.get("checked"):
                received.append(message)
                if message.get("checked") and message["turn"] == 3:
                    incoming.put_nowait({"type":"websocket.disconnect"})

        async def prepare(board, turn, *args):
            board.subject = "accent"
            board.scene = {"word": board.subject}
        async def receive():
            if sounds.db.execute("select 1 from pronunciation_checks where turn=3 and status='checking'").fetchone():
                third.set()
            return await incoming.get()

        ws.receive.side_effect = receive

        ws.send_json.side_effect = sent
        attempt(1)
        with patch.object(coach, "session", session), patch.object(coach, "judge", judge), \
                patch("server.canvas.Board.run", prepare):
            await asyncio.wait_for(converse(ws, sounds, "en-US", dict(sdp="offer", canvas=True)), 2)
        self.assertEqual(samples, [1, 3])
        self.assertEqual([m["turn"] for m in received if m.get("checked")], [1, 3])
        self.assertEqual([m["turn"] for m in received if m.get("correction")], [3])
        self.assertEqual(sounds.history("en-US")[0]["occurrences"], 2)
        client.cue.assert_not_awaited()

    async def test_pre_canvas_tab_receives_reference_from_voice_transcript(self):
        import asyncio
        from contextlib import asynccontextmanager
        from unittest.mock import AsyncMock, patch
        from server import visuals
        from server.call import converse

        user = " Tell me how you think I'm pronouncing the word immersion"
        events = asyncio.Queue()
        incoming = asyncio.Queue()
        client = AsyncMock(voice="old")
        client.read.side_effect = events.get
        client.connect.return_value = "answer"
        ws = AsyncMock()
        ws.receive_text.return_value = "ready"
        incoming.put_nowait({"type":"websocket.receive", "text":"onset"})

        async def receive():
            if incoming.empty():
                for text in (user[:-9], user[-9:]):
                    events.put_nowait({"method":"thread/realtime/transcript/delta",
                                       "params":{"role":"user","delta":text}})
                events.put_nowait({"method":"thread/realtime/transcript/done",
                                   "params":{"role":"user","text":user}})
                events.put_nowait({"method":"thread/realtime/closed"})
            return await incoming.get()

        ws.receive.side_effect = receive

        @asynccontextmanager
        async def session():
            yield client

        sounds = Sounds(":memory:")
        self.addCleanup(sounds.db.close)
        visuals.reference.cache_clear()
        self.addCleanup(visuals.reference.cache_clear)
        with patch.object(coach, "session", session), patch.dict(visuals.LEXICONS,
                {"en-US":"immersion\t/ˌɪˈmɝʒən/\n".encode()}):
            await asyncio.wait_for(converse(ws, sounds, "en-US", dict(sdp="offer")), 2)
        diagrams = [m.args[0] for m in ws.send_json.await_args_list if "visual" in m.args[0]]
        self.assertEqual([(m["turn"],m["visual"]["ipa"]) for m in diagrams], [(1,"ˌɪˈmɝʒən")])
