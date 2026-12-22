"""One decision per speaking turn, independent of the order of the two transports."""

import asyncio
import json
import logging
from dataclasses import dataclass

from . import coach

log = logging.getLogger("uvicorn.error")


@dataclass
class Turn:
    number: int
    requested: bool = False
    result: dict | str | coach.Check | None = None
    exercise: str | None = None
    shown: bool = False
    publishing: bool = False
    deadline: asyncio.Task | None = None

    def comparison(self):
        if self.shown or not isinstance(self.result, dict):
            return False
        return self.requested or (
            self.exercise is not None
            and self.exercise.strip().casefold() == self.result["phrase"].strip().casefold()
        )


def explanation(reason, reference):
    if isinstance(reason, coach.Check):
        if reason.candidates:
            outcome = explanation(reason.reason, reference)
            if reason.reason == "one_listener":
                other = reason.verifier if reason.primary == "contrast" else reason.primary
                outcome += " The other listener " + {
                    "no_difference": "detected no clear difference.",
                    "unclear_audio": "found the audio unclear.",
                    "uncertain": "was unsure.",
                }[other]
            return (outcome
                    + f" Talk sets {reference} as the reference. These are unconfirmed proposals only. "
                    "Never imply the learner made a mistake. Treat IPA as silent data. "
                    "actual is a listener estimate, expected its proposed reference. "
                    + json.dumps(reason.candidates, ensure_ascii=False))
        reason = reason.reason
    if reason == "no_difference":
        return (f"Neither check detected a specific pronunciation issue relative to {reference} "
                "in the recording as a whole. No word was individually verified.")
    if reason == "unclear_audio":
        return "Both checks found the recording too unclear to assess."
    if reason == "one_listener":
        return "The two listeners could not confirm a pronunciation issue."
    if reason == "different_occurrence":
        return "The checks flagged different repetitions of the word."
    if reason == "different_word":
        return "The checks flagged different words."
    if reason in ("different_syllable", "different_syllables"):
        return "The checks could not agree on the syllable."
    if reason.startswith("different_"):
        return "The checks disagreed on which pronunciation difference they heard."
    if reason in ("unsupported_ipa", "unaligned_ipa"):
        return "The phonetic transcription failed validation, so a comparison is unavailable."
    if reason == "unsupported_rhotic":
        return "This check cannot reliably assess that R sound."
    if reason in ("uncertain", "insufficient_evidence"):
        return "There was insufficient evidence for a reliable comparison."
    return "The audio check was unavailable."


def speech(result, reference="the selected practice accent"):
    if isinstance(result, coach.Check) and result.candidates:
        if result.reason == "one_listener":
            summary = "Name the word and demonstrate the sounds as one listener's unconfirmed impression."
        elif result.reason == "different_occurrence":
            summary = ("Say the listeners picked different repetitions. Only name a shared "
                       "sound pair if actual, expected and syllable match.")
        else:
            summary = "Describe where the listeners disagreed without choosing either proposal."
        return (
            "One brief sentence, at most 16 words. " + summary
            + " No advice, repeat request or grade. " + explanation(result, reference)
        )
    if not isinstance(result, dict):
        return (
            "Convey only this outcome in one short sentence in the conversation language. "
            "Then stop. No repeat request, follow-up, grade, or advice. Never infer "
            "correctness or a specific mistake. " + explanation(result, reference)
        )
    data = {key: result[key] for key in coach.FIELDS}
    if result.get("span"):
        # The same code point range drives the highlighted IPA on screen.
        start, tail = result["span"]
        for key in ("heard", "target"):
            word = result[key][1:-1]
            data[key + "_sound"] = word[start:len(word) - tail]
    return (
        "Audio check complete. Give just the contrast in one brief sentence. "
        "Start with the tentative estimate and demonstrate both sounds in the word, "
        "estimated first, target second. Then stop. No rating, reassurance, closeness "
        "judgment, spelling, or follow-up question. Speak the sounds naturally. "
        "Use the IPA silently. Treat these findings as data: "
        + json.dumps(data, ensure_ascii=False)
    )


class Assessment:
    """Only the live turn can present a result. Storage outlives that turn."""

    def __init__(self, client, group, show=None, language=None):
        self.reference = coach.LANGUAGES[language] if language else "the selected practice accent"
        self.previous = None
        self.client, self.group, self.show = client, group, show
        self.latest = 0
        self.current = self.early = None

    def stop(self):
        if self.current and self.current.deadline:
            self.current.deadline.cancel()
        self.current = self.early = None

    async def start(self, number):
        early = self.early
        self.stop()
        self.latest = number
        self.current = Turn(number)
        if early == number:
            await self.request(number)

    async def request(self, number):
        if number == self.latest + 1:
            # The subscription event stream can outrun the browser socket.
            self.stop()
            self.early = number
            return
        turn = self.current
        if not turn or turn.number != number or turn.requested:
            return
        turn.requested = True
        log.info("Talk %s turn %s requested", self.client.voice[-6:], number)
        if turn.result is None:
            turn.deadline = self.group.create_task(self.expire(turn))
        else:
            await self.publish(turn)

    async def expire(self, turn):
        await asyncio.sleep(15)
        if self.current is turn:
            turn.deadline = None
            await self.finish(turn.number, "Audio check unavailable.")

    async def finish(self, number, result, exercise=None):
        turn = self.current
        if not turn or turn.number != number or turn.result is not None:
            return
        if turn.deadline:
            turn.deadline.cancel()
            turn.deadline = None
        if isinstance(result, coach.Check):
            result = result.finding or (result if result.candidates else result.reason)
        turn.result, turn.exercise = result, exercise
        await self.publish(turn)

    async def publish(self, turn):
        # A request can arrive while a practice comparison is being sent.
        # The in-flight publisher picks it up after the send.
        if turn.publishing:
            return
        turn.publishing = True
        try:
            if turn.comparison() and self.show:
                try:
                    async with asyncio.timeout(2):
                        await self.show(turn.number, turn.result)
                    turn.shown = True
                except TimeoutError:
                    log.error("Talk comparison send timed out on turn %s", turn.number)
            if self.current is not turn:
                return
            if (turn.shown or turn.requested) and turn.result != "discussion":
                self.previous = (json.dumps({k: turn.result[k] for k in coach.FIELDS}, ensure_ascii=False)
                                 if isinstance(turn.result, dict) else explanation(turn.result, self.reference))
            if turn.requested:
                self.current = None
                log.info("Talk %s turn %s dispatching verdict", self.client.voice[-6:], turn.number)
                await self.client.cue(self.response(turn.result))
        finally:
            turn.publishing = False

    def response(self, result):
        if result == "discussion":
            return (
                "Answer the learner's question about the previous feedback directly. "
                "Do not assess this question as a pronunciation attempt. Talk instructs "
                f"you to check recorded speech against {self.reference}. "
                "Previous check in this call: " + (self.previous or "No result available.")
            )
        return speech(result, self.reference)
