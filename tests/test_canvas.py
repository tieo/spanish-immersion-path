import unittest
from server import canvas


class CanvasTest(unittest.TestCase):
    def test_edit_scene_and_reject_invalid_updates(self):
        initial = canvas.apply(None, ["draw", "orbit", ["dot","circle",100,80,10,"gold"]])
        moved = canvas.apply(initial, ["edit", ["dot","circle",100,80,10,"gold",[[2000,80,0]]]])
        self.assertNotEqual(initial, moved)
        zoomed = canvas.apply(initial, ["zoom", 100, 80, 2])
        self.assertEqual(zoomed["camera"], [100, 80, 2])
        self.assertEqual(canvas.apply(moved, ["remove","dot"])["items"], [])
        self.assertIsNone(canvas.apply(moved, ["clear"]))
        for bad in (["edit", ["dot","script"]], ["draw","x",["x","path","url(external)","ink"]],
                    ["draw","x",["x","text",2,4,"abc","red",[[200,float("nan"),4]]]],
                    ["edit",["x","circle",20,30,40,"mint",[[200,0,0],[100,0,0]]]],
                    ["seek",-1], ["draw","x"]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                canvas.apply(initial,bad)


class LiveTest(unittest.IsolatedAsyncioTestCase):
    async def test_stale_requests_never_replace_a_new_scene(self):
        import asyncio
        from unittest.mock import AsyncMock, patch
        ws = AsyncMock()
        waiting = asyncio.Event()

        async def late(context, emit):
            await context()
            waiting.set()
            try:
                await asyncio.Future()
            except asyncio.CancelledError:
                await emit(["clear"])

        with patch.object(canvas, "illustrate", late):
            async with asyncio.TaskGroup() as group:
                board = canvas.Board(ws, group, "en-US")
                board.scene = canvas.apply(None, ["draw","Moon",["m","circle",100,80,10,"gold"]])
                board.prepare(1)
                await board.request("Explain an eclipse", 1)
                await asyncio.wait_for(waiting.wait(), 1)
                board.prepare(2)
                await board.request("This belongs to the old turn", 1)
                await board.request("Pause.", 2)
                await board.request("Duplicate", 2)
                board.interrupt()
                await board.request("Late after mute", 2)
        ws.send_json.assert_awaited_once_with({"control": ["pause"], "turn": 2})
        self.assertEqual(board.scene["title"], "Moon")

    async def test_stream_objects_before_completion_and_preserve_earlier_items(self):
        from contextlib import asynccontextmanager
        from unittest.mock import AsyncMock, patch
        client, emit = AsyncMock(), AsyncMock()
        client.thread.return_value = "board"

        @asynccontextmanager
        async def session():
            yield client

        def delta(text):
            return {"method": "item/agentMessage/delta", "params": {"delta": text}}

        events = iter([delta('["draw","Wave",["a","path","M20 20L40'),
                       delta(' 20","mint"],["b","circle",'),
                       delta('40,20,6,"gold"]]'),
                       {"method": "turn/completed", "params": {"turn": {"status": "completed"}}}])

        async def read():
            event = next(events)
            if event["params"].get("delta", "").startswith("40,"):
                self.assertEqual(emit.await_count, 1)
            return event

        client.read.side_effect = read
        with patch.object(canvas.coach, "session", session):
            await canvas.illustrate(AsyncMock(return_value={}), emit)
        self.assertIn("draw_scene", [tool["name"] for tool in client.thread.await_args.kwargs["dynamicTools"]])
        self.assertEqual([x.args[0][0] for x in emit.await_args_list], ["draw", "edit"])

    async def test_voice_negotiation_forwards_delegated_answers(self):
        from unittest.mock import AsyncMock
        client = canvas.coach.Client(None)
        client.setup = AsyncMock()
        client.thread = AsyncMock(return_value="voice")
        client.send = AsyncMock()
        client.read = AsyncMock(return_value={"method":"thread/realtime/sdp","params":{"sdp":"answer"}})
        for modern in (False, True):
            client.assessments = modern
            await client.connect("en-US", [], "offer")
            params = client.send.await_args.kwargs
            self.assertTrue(params["clientManagedHandoffs"])
            self.assertEqual(params["delegationAckFiller"], not modern)
            self.assertIn(canvas.coach.ASSESS, params["prompt"])
            self.assertEqual(params["voice"], "spruce")
        await client.connect("es", [], "offer")
        self.assertEqual(client.send.await_args.kwargs["voice"], "tonada")
        self.assertNotIn("dynamicTools", client.thread.await_args.kwargs)
