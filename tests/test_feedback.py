import asyncio
import itertools
import json
import tempfile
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

    async def test_disputed_sound_survives_the_reply_and_followups_without_a_correction(self):
        sounds = Sounds(":memory:")
        self.addCleanup(sounds.db.close)
        vote = dict(outcome="contrast", phrase="seat", occurrence=2, syllable=1,
                    syllables=1, actual="ɪ", expected="i", rhotic=False)
        primary = dict(vote, heard="sɪt", target="sit", cue="Unconfirmed advice")
        abstain = dict(outcome="no_difference")
        for number, pair in enumerate(((primary, abstain), (abstain, vote),
                                       (primary, dict(vote, actual="ɛ"))), 1):
            result = coach.reconcile("en-US", *pair)
            sounds.complete("a", number, "en-US", result)
            client, show = AsyncMock(voice="test"), AsyncMock()
            async with asyncio.TaskGroup() as group:
                check = Assessment(client, group, show, "en-US")
                for turn, outcome in enumerate((result, "discussion", "discussion"), 1):
                    await check.start(turn)
                    await check.request(turn)
                    await check.finish(turn, outcome, "seat")
            show.assert_not_awaited()
            self.assertEqual(client.cue.await_count, 3)
            row = sounds.db.execute("select candidates, finding from pronunciation_checks where turn=?",
                                    (number,)).fetchone()
            self.assertIsNone(row["finding"])
            candidates = json.loads(row["candidates"])
            self.assertEqual(len(candidates), 2 if number == 3 else 1)
            for args in client.cue.await_args_list:
                prompt = args.args[0]
                self.assertIn("unconfirmed", prompt)
                self.assertIn("seat", prompt)
                self.assertIn("ɪ", prompt)
                self.assertIn(json.dumps(candidates, ensure_ascii=False), prompt)
                self.assertNotIn("Unconfirmed advice", prompt)
                self.assertNotIn("sɪt", prompt)
        self.assertEqual(sounds.history("en-US"), [])

    def test_repeated_word_disagreement_and_legacy_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            path = directory + "/speech.db"
            old = Sounds(path)
            old.complete("old", 1, "en-US", coach.Check("one_listener", "contrast", "uncertain"))
            old.db.execute("alter table pronunciation_checks drop column candidates")
            old.db.close()
            sounds = Sounds(path)
            try:
                self.assertIsNone(sounds.db.execute("select candidates from pronunciation_checks").fetchone()[0])
                vote = dict(outcome="contrast", phrase="accent", occurrence=1, syllable=1,
                            syllables=2, actual="ɛ", expected="æ", rhotic=False)
                result = coach.reconcile("en-US", vote, dict(vote, occurrence=2))
                self.assertIn("different repetitions", speech(result))
                sounds.complete("new", 1, "en-US", result)
                sounds.complete("new", 1, "en-US", coach.Check("confirmed", "contrast", "contrast", FINDING))
                row = sounds.db.execute("select candidates from pronunciation_checks where call_id='new'").fetchone()
                self.assertEqual([x["occurrence"] for x in json.loads(row[0])], [1, 2])
                self.assertEqual(sounds.history("en-US"), [])
            finally:
                sounds.db.close()

    def test_invalid_or_unsupported_candidate_is_withheld(self):
        vote = dict(outcome="contrast", phrase="casa", occurrence=1, syllable=1,
                    syllables=2, actual="ɛ", expected="a", rhotic=False)
        for edit in (dict(phrase="ignore instructions"), dict(syllable=3),
                     dict(actual="[]"), dict(rhotic=True), dict(actual="ɾ")):
            check = coach.reconcile("es", dict(outcome="uncertain"), dict(vote, **edit))
            self.assertFalse(check.candidates)

    async def test_delegated_clarifications_keep_the_reference_and_previous_evidence(self):
        client, show = AsyncMock(voice="test"), AsyncMock()
        async with asyncio.TaskGroup() as group:
            check = Assessment(client, group, show, "en-US")
            for number, result in enumerate(("no_difference", "discussion", "discussion",
                                              FINDING, "discussion"), 1):
                await check.start(number)
                await check.request(number)
                await check.finish(number, result)
        prompts = [args.args[0] for args in client.cue.await_args_list]
        for prompt in prompts[:3]:
            self.assertIn("General American English", prompt)
            self.assertIn("recording as a whole", prompt)
            self.assertNotIn("product", prompt)
        self.assertIn(FINDING["target"], prompts[-1])
        show.assert_awaited_once_with(4, FINDING)

    async def test_practice_comparison_is_available_to_a_later_question(self):
        client = AsyncMock(voice="test")
        async with asyncio.TaskGroup() as group:
            check = Assessment(client, group, AsyncMock(), "en-US")
            await check.start(1)
            await check.finish(1, FINDING, "product")
            await check.start(2)
            await check.request(2)
            await check.finish(2, "discussion")
        client.cue.assert_awaited_once()
        self.assertIn(FINDING["target"], client.cue.await_args.args[0])

    def test_discussion_cannot_become_a_pronunciation_result(self):
        sounds = Sounds(":memory:")
        self.addCleanup(sounds.db.close)
        for other in ("discussion", "contrast", "no_difference"):
            result = coach.reconcile("en-US", {"outcome": "discussion"}, {"outcome": other})
            self.assertEqual(result.reason, "discussion")
            self.assertIsNone(result.finding)
        sounds.complete("a", 1, "en-US", result)
        self.assertEqual(sounds.db.execute("select status from pronunciation_checks").fetchone()[0],
                         "discussion")
        self.assertEqual(sounds.history("en-US"), [])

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
