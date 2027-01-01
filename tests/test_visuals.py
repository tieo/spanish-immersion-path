import json
import unittest
from unittest.mock import AsyncMock, Mock, patch

from server.visuals import Display, DrawingTools, command, RIG


class VisualTest(unittest.IsolatedAsyncioTestCase):
    def test_articulators_and_chart(self):
        args = dict(ipa="ˈpe.ro", word="perro", focus="r")
        frames = [dict(sound="r", ms=50, **{k: v for k in RIG}) for v in (0, 0.5, 1)]
        self.assertEqual(command("show_mouth", dict(args, frames=frames))["frames"], frames)
        self.assertEqual(command("show_vowels", dict(args, focus="e"))["view"], "vowels")
        for bad in (dict(focus=""), dict(ipa=""), dict(focus="ɛ"), dict(frames=[]),
                    dict(frames=frames * 20), dict(frames=[dict(sound="r", ms=50, jaw=1.1)]),
                    dict(frames=[dict(sound="r", ms=50, jaw=float("nan"))]),
                    dict(frames=[dict(sound="r", ms=0)]), dict(frames=[dict(sound="r", ms=80, html="")])):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                command("show_mouth", dict(args, **bad))
        with self.assertRaises(ValueError):
            command("show_vowels", args)

    async def test_tool_is_scoped_to_call_turn_and_deadline(self):
        client, emit = Mock(drawing_thread="voice"), AsyncMock()
        client.proc.stdin.drain = AsyncMock()
        display = DrawingTools(client, emit)
        start = dict(method="turn/started", params=dict(threadId="voice", turn=dict(id="demo")))
        params = dict(threadId="voice", turnId="demo", callId="one", tool="show_mouth",
                      arguments=dict(word="accent", ipa="ˈæk.sɛnt", focus="æ"))

        async def send(**change):
            await display.event(dict(method="item/tool/call", id=42, params=dict(params, **change)))
            return json.loads(client.proc.stdin.write.call_args.args[0])["result"]["success"]

        await display.event(start)
        self.assertTrue(await send())
        self.assertTrue(await send())
        self.assertFalse(await send(threadId="other"))
        self.assertFalse(await send(turnId="other"))
        await display.event(start)
        with patch("server.visuals.time.monotonic", return_value=display.turn[1]+16):
            self.assertFalse(await send(callId="three"))
        emit.assert_awaited_once()

    def test_preview_and_upgrade_share_one_release(self):
        from types import SimpleNamespace
        from server.call import asset, preview, REVISION
        page = preview(None)
        self.assertIn("no-store", page.headers["cache-control"])
        for name in ("talk.js", "mouth.js", "talk.css"):
            self.assertIn(f"/static/{name}?v={REVISION}", page.body.decode())
        serve = asset("talk.js")
        self.assertEqual(serve(SimpleNamespace(query_params={"module": "stale"})).status_code, 409)
        module = serve(SimpleNamespace(query_params={"module": REVISION}))
        self.assertEqual(module.status_code, 200)
        for part in ("function mouthDiagram", "export {talkCard}", "export const css"):
            self.assertIn(part, module.body.decode())

    async def test_reference_from_stream_before_turn_ends(self):
        from server import visuals
        english = "accent\t/ˈækˌsɛnt/, /əkˈsɛnt/\nimprove\t/ˌɪmˈpɹuv/\n".encode()
        spanish = "perro\t/pero/\n".encode()
        visuals.reference.cache_clear()
        self.addCleanup(visuals.reference.cache_clear)
        with patch.dict(visuals.LEXICONS, {"en-US": english, "es": spanish}):
            for language, parts, focus in [
                ("en-US", ["What do you think about the way I say", " accent"], "æ"),
                ("en-US", ["My pronunciation of", " the", " word", " improve"], "u"),
                ("es", ["Cómo se pronuncia", " perro"], "e")]:
                ws = AsyncMock()
                display = Display(ws, language)
                for text in parts:
                    await display.transcript({"role":"user", "delta":text}, False, 1)
                ws.send_json.assert_awaited_once()
                self.assertEqual(ws.send_json.await_args.args[0]["visual"]["focus"], focus)
                await display.transcript({"role":"user", "text":"".join(parts)}, True, 1)
                display.interrupt()
                for text in ("An accent is interesting", "How do I pronounce it?", "Pronounce missing"):
                    await display.transcript({"role":"user","text":text}, True, 2)
                ws.send_json.assert_awaited_once()

    async def test_old_tab_turn_order_and_interruption(self):
        from server import visuals
        ws = AsyncMock()
        relay = visuals.LegacyReferences(ws, "en-US")
        text = "Tell me how you think I'm pronouncing the word immersion"
        with patch.object(visuals, "reference", return_value={"word": "immersion"}):
            await relay.receive(text, True)
            ws.send_json.assert_not_awaited()
            await relay.onset(1)
            ws.send_json.assert_awaited_once_with({"visual":{"word":"immersion"}, "turn":1})
            await relay.onset(2)
            relay.stop()
            await relay.receive(text, True)
            await relay.onset(3)
            await relay.onset(4)
            await relay.receive(text, True)
            ws.send_json.assert_awaited_once()
            await relay.receive(text, True)
            self.assertEqual(ws.send_json.await_args.args[0]["turn"], 4)
