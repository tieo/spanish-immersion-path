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

FORMAT = """["draw","accessible title",item,...] replaces the board. ["edit",item,...] adds or replaces by id.
["remove","id",...] deletes objects. ["clear"] clears. ["keep"] leaves the board alone.
["zoom",cx,cy,factor] focuses on a point at 1 to 5 times magnification. Reset with ["zoom",180,140,1].
Use a colored path with an arrowhead or ring to point at or highlight an object.
["pause"], ["resume"], ["replay"], ["seek",milliseconds] control the current animation.
An item is one array. Coordinates are absolute, origin top left. Text centered, 16px.
[id,"circle",cx,cy,radius,color]
[id,"rect",left,top,width,height,color]
[id,"path","SVG path data",color] stroked, no fill. Use curves or arrowheads as needed.
[id,"text",x,y,"short label",color]
Colors: mint, gold, ink, blue, pink, dim, dark. For motion append one more field to
any item: an array of keyframes [milliseconds,dx,dy,optional rotation degrees,optional scale,
optional opacity]. Transforms relative to original center, start at rest. Use smooth
slow movements over 2 to 6 seconds, ending in a useful still. Maximum 20 seconds.
"""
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


TOOLS = [{"type": "function", "name": "draw_scene", "description": "Draw or control the shared scene.",
          "inputSchema": {"type": "object", "required": ["command"], "additionalProperties": False,
                          "properties": {"command": {"type": "string", "maxLength": 16000}}}},
         tool("show_mouth", "Animate a pronunciation or pose the mouth explicitly.",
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
    def __init__(self, ws, language="en-US", board=None):
        self.board = board
        self.language = language
        self.ws = ws
        self.interrupt()

    def interrupt(self):
        if self.board:
            self.board.interrupt()
        self.text = ""
        self.shown = None

    async def transcript(self, part, final, number):
        if not number:
            return
        self.text = (part["text"] if final else self.text + part["delta"])[-1200:]
        if self.board and final:
            await self.board.request(part["text"], number)
        match = REQUEST.search(self.text)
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
            if self.board:
                self.board.scene = visual
                self.board.subject = word
            self.shown = word


class LegacyReferences:
    """Older tabs send onset and PCM, but no text or canvas capability.

    The two streams can arrive in either order. Match their user turns
    by ordinal and never let this path start asynchronous drawing work.
    """
    def __init__(self, ws, language):
        self.display = Display(ws, language)
        self.index = 1
        self.completed = None
        self.active = None
        self.buffer = ""
        self.enabled = True

    def stop(self):
        self.active = None
        self.display.interrupt()

    async def onset(self, turn):
        self.stop()
        self.active = turn
        if self.completed and self.completed[0] == turn:
            await self.display.transcript({"text": self.completed[1]}, True, turn)
            self.completed = None
        elif self.enabled and turn == self.index and self.buffer:
            await self.display.transcript({"text": self.buffer}, True, turn)

    async def receive(self, text, final):
        if not self.enabled:
            return
        self.buffer = (text if final else self.buffer + text)[-1200:]
        if self.active == self.index:
            await self.display.transcript({"text": self.buffer}, True, self.index)
        if final:
            self.completed = (self.index, self.buffer)
            self.buffer = ""
            self.index += 1


class Presentation:
    """Adapt one comparison to the display capabilities negotiated for this call."""

    def __init__(self, display, legacy, practice):
        self.display, self.legacy, self.practice = display, legacy, practice

    @property
    def simple(self):
        return self.legacy is not None and self.legacy.enabled

    def exercise(self, number):
        # A retained picture supplies visual context, never evidence that
        # the learner requested a check of the same word on a later turn.
        if self.simple:
            return (self.legacy.display.shown or self.practice) if self.legacy.active == number else None
        board = self.display.board
        return board.subject or self.practice

    async def show(self, number, finding):
        message = {"turn": number, "correction": finding, "receipt": True}
        board = self.display.board
        board.interrupt()
        # Pre-canvas tabs place feedback inside the collapsed transcript
        # when sent a diagram. Their renderer cannot be replaced mid-call.
        if not self.simple:
            visual = target_diagram(finding)
            if visual:
                message["visual"] = board.scene = visual
            elif board.scene:
                message["control"] = ["clear"]
                board.scene = None
        await self.display.ws.send_json(message)


def target_diagram(finding):
    # A dictionary's first stressed vowel may have nothing to do with
    # the contrast. Illustrate only a sound inside the confirmed segment.
    if not finding.get("span"):
        return None
    ipa = finding["target"][1:-1]
    start, tail = finding["span"]
    change = ipa[start:len(ipa) - tail]
    focus = next((sound for sound in change if sound in SOUNDS), None)
    if focus is None:
        return None
    try:
        diagram = command("show_mouth", dict(word=finding["phrase"], ipa=ipa, focus=focus))
        diagram["focusIndex"] = sum(s in SOUNDS for s in ipa[:start])
        return diagram
    except ValueError:
        # Valid IPA can include marks outside the mouth renderer's inventory.
        log.warning("Comparison has no supported mouth diagram")
        return None


class DrawingTools:
    def __init__(self, client, emit):
        self.client = client
        self.emit = emit
        self.sent = set()
        self.turn = None

    async def event(self, event):
        method = event.get("method")
        p = event.get("params", {})
        if method == "turn/started" and p["threadId"] == self.client.drawing_thread:
            self.turn = (p["turn"]["id"], time.monotonic())
            self.sent.clear()
        if method != "item/tool/call":
            return
        ok, message = False, "Expired demonstration. Stop."
        if (self.turn and p["threadId"] == self.client.drawing_thread and
                self.turn[0] == p["turnId"] and time.monotonic() - self.turn[1] < 15):
            try:
                if p["callId"] not in self.sent:
                    async with asyncio.timeout(2):
                        if p["tool"] == "draw_scene":
                            args = p["arguments"]
                            raw = args.get("command") if isinstance(args, dict) else None
                            if not isinstance(raw, str) or len(raw) > 16000:
                                raise ValueError("invalid command")
                            await self.emit(json.loads(raw))
                        else:
                            await self.emit(["illustration", p["tool"], p["arguments"]])
                    self.sent.add(p["callId"])
                ok, message = True, "Sent to the display."
            except (ValueError, TimeoutError, RecursionError) as error:
                message = str(error) or "Display timed out"
                log.error("Live display failed (%s)", message)
        result = {"success": ok, "contentItems": [{"type": "inputText", "text": message}]}
        self.client.proc.stdin.write(json.dumps({"id": event["id"], "result": result}).encode() + b"\n")
        await self.client.proc.stdin.drain()
