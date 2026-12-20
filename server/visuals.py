"""Bounded animation commands for the subscription conversation's client tools."""

import asyncio
import json
import logging
import mmap
import os
import re
import time
from functools import lru_cache

log = logging.getLogger(__name__)

DIRECTOR = """You control a pronunciation diagram during a live conversation.
For a pronunciation request call show_mouth immediately for the target word in the
practice language. For a vowel chart or vowel comparison use show_vowels.
Never infer how the learner pronounced it from spelling or make a diagnosis.
Use only these drawing tools. No workspace, external actions or other tools.
Use broad IPA with stress and syllable dots. Use English ɹ and Spanish ɾ vs r.
For a demonstration use
the built-in sequence by default. For specific movements use timed frames,
each starting from its IPA sound with optional independent articulator overrides.
One frame holds a pose. End after drawing, without a written explanation."""
RIG = {
    "jaw": "closed to open", "front": "back to front tongue body",
    "height": "low to high tongue body", "tip": "low to palate contact",
    "curl": "forward to curled back tongue tip", "round": "spread to rounded lips",
    "protrude": "relaxed to protruded lips", "seal": "open to sealed lips",
    "bite": "lower lip to upper teeth", "nasal": "closed to open nasal passage",
    "voice": "unvoiced to voiced", "lateral": "central to lateral air escape",
    "air": "blocked to free airflow",
}
FRAME = {"type": "object", "additionalProperties": False, "required": ["sound", "ms"],
         "properties": {"sound": {"type": "string", "description": "One IPA segment"},
                        "ms": {"type": "integer", "minimum": 40, "maximum": 3000},
                        **{k: {"type": "number", "minimum": 0, "maximum": 1, "description": v}
                           for k, v in RIG.items()}}}
BASE = {"word": {"type": "string", "maxLength": 48},
        "ipa": {"type": "string", "maxLength": 64, "description": "IPA without slashes"},
        "focus": {"type": "string", "description": "One IPA sound to hold after the demonstration"}}


def tool(name, description, **extra):
    return {"type": "function", "name": name, "description": description,
            "inputSchema": {"type": "object", "required": list(BASE),
                            "properties": {**BASE, **extra}, "additionalProperties": False}}


TOOLS = [tool("show_mouth", "Animate a pronunciation or pose the mouth explicitly.",
              frames={"type": "array", "items": FRAME, "minItems": 1, "maxItems": 48}),
         tool("show_vowels", "Plot the target vowel against familiar reference words.")]
SOUNDS = "iyɪʏʊueøɘɵɤoəɛœɜɞʌɔæɐaɶɑɒɨʉɯɚɝpbtdʈɖcɟkɡgqɢʔmɱnɳɲŋɴʙrʀɾɽɸβfvθðszʃʒʂʐçʝxɣχʁħʕhɦɬɮʋɹɻjɰlɭʎʟwɥɫ"


def command(name, args):
    if name not in ("show_mouth", "show_vowels") or not isinstance(args, dict):
        raise ValueError("unknown visual")
    if args.keys() - BASE.keys() - ({"frames"} if name == "show_mouth" else set()):
        raise ValueError("unknown fields")
    if not all(isinstance(args.get(k), str) and args[k].strip() and
               args[k].isprintable() and len(args[k]) <= size
               for k, size in (("word", 48), ("ipa", 64), ("focus", 1))):
        raise ValueError("invalid labels")
    ipa = args["ipa"].strip("/[] ")
    if not re.fullmatch(f"[{SOUNDS}ˈˌ. ːˑ̪̞̥̩̃ʰʷʲ̯͡˞ˠ̚]+", ipa) or args["focus"] not in SOUNDS:
        raise ValueError("unsupported IPA")
    if name == "show_vowels" and args["focus"] not in SOUNDS[:SOUNDS.index("p")]:
        raise ValueError("expected a vowel")
    if "frames" in args:
        frames = args["frames"]
        if not isinstance(frames, list) or not 1 <= len(frames) <= 48:
            raise ValueError("invalid sequence")
        for frame in frames:
            if not isinstance(frame, dict) or type(frame.get("ms")) is not int or not 40 <= frame["ms"] <= 3000:
                raise ValueError("invalid timing")
            sound = frame.get("sound")
            if not isinstance(sound, str) or len(sound) != 1 or sound not in SOUNDS:
                raise ValueError("unknown sound")
            for key, value in frame.items():
                if key not in ("sound", "ms") and (key not in RIG or type(value) not in (int, float) or not 0 <= value <= 1):
                    raise ValueError("invalid movement")
        if sum(f["ms"] for f in frames) > 20000:
            raise ValueError("sequence too long")
    elif args["focus"] not in ipa:
        raise ValueError("focus absent from word")
    return {**args, "ipa": ipa, "view": "mouth" if name == "show_mouth" else "vowels"}


# Match only explicit requests. A mention of a word in ordinary conversation
# is not a request for a lesson. Resolve the target from streamed text.
REQUEST = re.compile(
    r"\b(?:pronounce|pronouncing|pronunciation of|way i say|how i say|how (?:do|should) i say|"
    r"pronuncia|pronuncio|pronunciar|pronunciación de|cómo digo|how do you say|i pronounced)\s+"
    r"(?:(?:the word|la palabra)\s+)?[“\"‘']?([^\W\d_]+)", re.I)
FEEDBACK = re.compile(r"\b(pronounc\w*|pronuncia\w*|pronunciación|way i say|how i say)\b", re.I)
VOWELS = SOUNDS[:SOUNDS.index("p")]


def dictionary(path):
    with open(path, "rb") as source:
        return mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ)


LEXICONS = {lang: dictionary(os.environ[key]) for lang, key in
            (("en-US", "SIP_IPA_EN"), ("es", "SIP_IPA_ES")) if key in os.environ}


@lru_cache(maxsize=1024)
def reference(language, word):
    lexicon = LEXICONS.get(language)
    if lexicon is None:
        return None
    key = word.encode() + b"\t"
    start = 0 if lexicon[:len(key)] == key else lexicon.find(b"\n" + key) + 1
    if lexicon[start:start+len(key)] != key:
        return None
    raw = lexicon[start+len(key):start+len(key)+256].split(b"\n", 1)[0].decode(errors="replace")
    ipa = raw.split(",", 1)[0].strip(" /\r")
    focus = next((s for s in ipa.partition("ˈ")[2] or ipa if s in VOWELS), None)
    if not focus:
        return None
    try:
        return command("show_mouth", dict(word=word, ipa=ipa, focus=focus))
    except ValueError:
        # Some dictionary entries use notation outside the renderer's inventory.
        log.warning("Unsupported IPA dictionary entry in %s", language)
        return None


class Display:
    def __init__(self, client, ws, language="en-US"):
        self.language = language
        self.client, self.ws = client, ws
        self.sent = set()
        self.interrupt()

    def interrupt(self):
        self.turn = None
        self.text = ""
        self.response = ""
        self.shown = None

    async def transcript(self, part, final, number):
        if not number:
            return
        if part["role"] == "user":
            self.text = (part["text"] if final else self.text + part["delta"])[-512:]
            match = REQUEST.search(self.text)
        elif part["role"] == "assistant" and not self.shown and FEEDBACK.search(self.text):
            # For an open pronunciation question the coach models a word first.
            # Only show it if the learner actually said it.
            self.response = (part["text"] if final else self.response + part["delta"])[:96]
            match = re.match(r'^\s*[“"]?([^\W\d_]+)[”"]?[.,:!?]', self.response)
            if match and match[1].casefold() not in re.findall(r"[^\W\d_]+", self.text.casefold()):
                return
        else:
            return
        if not match:
            return
        word = match[1].casefold()
        if word == self.shown or len(word) > 48 or word in (
                "the", "word", "la", "palabra", "this", "that", "it", "my", "a"):
            return
        visual = reference(self.language, word)
        if visual:
            async with asyncio.timeout(2):
                await self.ws.send_json({"visual": visual, "turn": number})
            self.shown = word

    async def event(self, event, number):
        method = event.get("method")
        p = event.get("params", {})
        if method in ("thread/realtime/transcript/delta", "thread/realtime/transcript/done"):
            try:
                await self.transcript(p, method.endswith("/done"), number)
            except TimeoutError:
                log.error("Reference diagram delivery timed out")
        if method == "turn/started" and p["threadId"] == self.client.voice:
            self.turn = (p["turn"]["id"], number, time.monotonic())
            self.sent.clear()
        if method != "item/tool/call":
            return
        ok, message = False, "Expired demonstration. Stop."
        if (self.turn and p["threadId"] == self.client.voice and
                self.turn[:2] == (p["turnId"], number) and time.monotonic() - self.turn[2] < 15):
            try:
                visual = command(p["tool"], p["arguments"])
                if p["callId"] not in self.sent:
                    async with asyncio.timeout(2):
                        await self.ws.send_json({"visual": visual, "turn": number})
                    self.sent.add(p["callId"])
                ok, message = True, "Sent to the display."
            except (ValueError, TimeoutError) as error:
                message = str(error) or "Display timed out"
                log.error("Pronunciation display failed (%s)", message)
        result = {"success": ok, "contentItems": [{"type": "inputText", "text": message}]}
        self.client.proc.stdin.write(json.dumps({"id": event["id"], "result": result}).encode() + b"\n")
        await self.client.proc.stdin.drain()
