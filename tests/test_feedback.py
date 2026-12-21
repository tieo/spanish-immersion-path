import asyncio
import itertools
import json
import unittest
from unittest.mock import AsyncMock, patch

from server import canvas, coach, visuals
from server.call import Sounds
from server.feedback import Assessment, speech


FINDING = dict(phrase="product", heard="[ˈpɹoʊ.dʌkt]", target="/ˈpɹɑ.dʌkt/",
               span=[3, 5], cue="Open your jaw.")


class FeedbackTest(unittest.IsolatedAsyncioTestCase):
    async def test_duplicate_requests_results_and_cancel_in_every_order(self):
        for order in set(itertools.permutations("rrffx")):
            with self.subTest(order=order):
                client, show = AsyncMock(voice="test"), AsyncMock()
                async with asyncio.TaskGroup() as group:
                    check = Assessment(client, group, show)
                    await check.start(1)
                    for event in order:
                        if event == "r":
                            await check.request(1)
                        elif event == "f":
                            await check.finish(1, FINDING)
                        else:
                            check.stop()
                before = order[:order.index("x")]
                count = int("r" in before and "f" in before)
                self.assertEqual(show.await_count, count)
                self.assertEqual(client.cue.await_count, count)

    async def test_timeout_and_late_result_cannot_contradict_each_other(self):
        client, show = AsyncMock(voice="test"), AsyncMock()
        async with asyncio.TaskGroup() as group:
            check = Assessment(client, group, show)
            await check.start(1)
            with patch("server.feedback.asyncio.sleep", AsyncMock()):
                await check.request(1)
                await check.current.deadline
            await check.finish(1, FINDING, "product")
        show.assert_not_awaited()
        client.cue.assert_awaited_once()
        self.assertNotIn("product", client.cue.await_args.args[0])

    async def test_slow_display_does_not_cancel_speech(self):
        client = AsyncMock(voice="test")
        async with asyncio.TaskGroup() as group:
            check = Assessment(client, group, AsyncMock(side_effect=TimeoutError))
            await check.start(1)
            await check.request(1)
            with self.assertLogs("uvicorn.error", level="ERROR"):
                await check.finish(1, FINDING)
        client.cue.assert_awaited_once_with(speech(FINDING))

    async def test_practice_and_late_request_share_one_display(self):
        client = AsyncMock(voice="test")
        async with asyncio.TaskGroup() as group:
            show = AsyncMock()
            check = Assessment(client, group, show)
            await check.start(1)
            await check.finish(1, FINDING, "Product")
            await check.request(1)
        show.assert_awaited_once_with(1, FINDING)
        client.cue.assert_awaited_once_with(speech(FINDING))

    async def test_retained_scene_is_not_a_request(self):
        ws = AsyncMock()
        async with asyncio.TaskGroup() as group:
            board = canvas.Board(ws, group, "en-US")
            display = visuals.Display(ws, "en-US", board)
            board.scene = visuals.target_diagram(FINDING)
            board.subject = "product"
            with patch.object(board, "run", AsyncMock()):
                board.prepare(2)
                self.assertIsNone(visuals.Presentation(display, None, None).exercise(2))
                self.assertEqual(visuals.Presentation(display, None, "product").exercise(2), "product")
                legacy = visuals.LegacyReferences(ws, "en-US")
                await legacy.onset(2)
                self.assertEqual(visuals.Presentation(display, legacy, "product").exercise(2), "product")

    def test_exact_contrast_for_speech_and_diagram(self):
        cue = speech(FINDING)
        data = json.loads(cue[cue.index("{"):])
        self.assertEqual((data["heard_sound"], data["target_sound"]), ("oʊ", "ɑ"))
        visual = visuals.target_diagram(dict(FINDING, phrase="papa", heard="[ˈpa.pɛ]",
                                             target="/ˈpa.pa/", span=[5, 0]))
        self.assertEqual((visual["focus"], visual["focusIndex"]), ("a", 3))

    def test_no_contrast_keeps_the_reason_and_both_votes(self):
        sounds = Sounds(":memory:")
        self.addCleanup(sounds.db.close)
        vote = dict(outcome="contrast", phrase="product", occurrence=1, syllable=1,
                    syllables=2, actual="oʊ", expected="ɑ", rhotic=False)
        primary = dict(vote, heard="ˈpɹoʊ.dʌkt", target="ˈpɹɑ.dʌkt", cue="Open.")
        silent = dict(outcome="unclear_audio")
        same = dict(outcome="no_difference")
        cases = [
            (same, same, "no_difference"),
            (silent, silent, "unclear_audio"),
            (same, silent, "insufficient_evidence"),
            (primary, same, "one_listener"),
            (silent, vote, "one_listener"),
            (primary, dict(vote, occurrence=2), "different_occurrence"),
            (primary, dict(vote, actual="ɛ"), "different_actual"),
            (dict(primary, heard="pro-duct"), vote, "unsupported_ipa"),
            (dict(primary, heard="ˈpɹoʊdʌkt"), vote, "unaligned_ipa"),
        ]
        for number, (a, b, reason) in enumerate(cases, 1):
            with self.subTest(reason=reason):
                check = coach.reconcile("en-US", a, b)
                self.assertIsNone(check.finding)
                sounds.complete("a", number, "en-US", check)
                row = sounds.db.execute("""select reason, primary_outcome, verifier_outcome, finding
                    from pronunciation_checks where turn=?""", (number,)).fetchone()
                self.assertEqual(tuple(row), (reason, a["outcome"], b["outcome"], None))
                self.assertIn("No repeat request", speech(check.reason))
        self.assertEqual(sounds.history("en-US"), [])
        self.assertEqual(coach.reconcile("es", primary, dict(vote, rhotic=True)).reason,
                         "different_rhotic")
        self.assertEqual(coach.reconcile("es", primary, dict(vote, phrase="otro", rhotic=True)).reason,
                         "different_word")

    def test_persistent_evidence_and_receipt_are_scoped_to_the_call(self):
        sounds = Sounds(":memory:")
        self.addCleanup(sounds.db.close)
        sounds.check_status("a", 1, "checking", 7000)
        sounds.complete("a", 1, "en-US", coach.Check("confirmed", "contrast", "contrast", FINDING))
        sounds.complete("a", 1, "en-US", coach.Check("uncertain", "uncertain", "uncertain"))
        sounds.rendered("b", 1)
        row = sounds.db.execute("select * from pronunciation_checks").fetchone()
        self.assertEqual(json.loads(row["finding"]), FINDING)
        self.assertEqual((row["status"], row["audio_ms"], row["rendered"]), ("correction", 7000, None))
        sounds.rendered("a", 1)
        self.assertTrue(sounds.db.execute("select rendered from pronunciation_checks").fetchone()[0])
