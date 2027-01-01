"""The learner's app: next unit, ratings, Anki, over HTTP, and the MCP
endpoint (/mcp) Claude uses for the talk unit.

Environment:
  SIP_DATA      the repository's data/ directory (vocab_check.json)
  SIP_CATALOG   the unit catalog (default: SIP_STATE/catalog.npz)
  SIP_STATE     writable state directory: learner.db and the Anki collection copy
  ANKIWEB_HKEY  AnkiWeb sync key (pipeline/progress.py hostkey), or ANKIWEB_HKEY_FILE
                naming a file that holds it; without either Anki is left alone
  PORT          port on 127.0.0.1 (default 8097)
  SIP_OAUTH_... who may use /mcp, see oauth.py

Run: python -m server.app
"""

import json
import os
import time
from datetime import datetime, time as wall_time, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path

import uvicorn
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import reports

reports.init()

from . import collection, oauth, picker, reminders, tutor, vocab  # noqa: E402
from .catalog import Catalog  # noqa: E402
from .state import Store  # noqa: E402

DATA = Path(os.environ.get("SIP_DATA", Path(__file__).resolve().parent.parent / "data"))
STATE = Path(os.environ.get("SIP_STATE", Path(__file__).resolve().parent.parent / "build" / "server"))
STATIC = Path(__file__).resolve().parent / "static"
STATE.mkdir(parents=True, exist_ok=True)

# The catalog is published into the state directory (pipeline/publish.py); a local run
# without one reads the pipeline's own.
CATALOG = Path(os.environ.get("SIP_CATALOG", STATE / "catalog.npz"))
catalog = Catalog(CATALOG if CATALOG.exists() else DATA.parent / "build" / "catalog.npz")
check = vocab.Check(DATA / "vocab_check.json")
store = Store(STATE / "learner.db")
anki = collection.connect(str(STATE))
anki.sync_media()
# Words introduced while Anki was unreachable or not yet set up reach it now; cards
# already unsuspended are left as they are.
anki.introduce(store.introduced_in_order())


def ok(data):
    return JSONResponse(data)


def state(request):
    daily = store.daily_listening_since(date(STAT_DAYS - 1))
    days, streak = activity(anki.stats(1, sync=False), store.finished(), daily)
    today = days.get(date(0), {"video": 0, "talk": 0, "anki": 0, "type": 0, "vocab": 0})
    open_unit = store.open_unit()
    if open_unit and open_unit["kind"] == "video" and open_unit["unit"] in catalog.by_id:
        open_unit = {**catalog.by_id[open_unit["unit"]].public(), **open_unit}
    return ok({
        "level": store.level,
        "floor": catalog.floor,
        "open": open_unit,
        "seconds": store.seconds_done() + store.daily_listening_seconds(),
        "units_done": len(store.done()),
        "units": len(catalog.units),
        "words_introduced": len(store.introduced()),
        "today_seconds": today["video"] + today["talk"] + today["anki"] + today["type"] + today["vocab"],
        "streak": streak,
        "learning_now": [n.split("|")[0] for n in store.introduced_in_order()[-12:]],
        "anki": anki.status(),
        "modes": {m: m in picker.AVAILABLE for m in picker.MODES},
    })


def next_unit(request):
    mode = request.query_params.get("mode", "best")
    if mode not in picker.MODES:
        return JSONResponse({"error": f"unknown mode {mode}"}, status_code=400)
    if mode == "best":
        anki.sync()
    res = picker.pick(mode, catalog, store, anki.status(), anki.recall())
    for o in res["options"]:
        if o["kind"] == "vocab":
            o["items"] = check.draw()
        if o["kind"] == "type":
            # Words whose card has no recording cannot be dictated.
            words = anki.words(o.pop("notes"))
            o["words"] = [{"note": k, **w} for k, w in words.items() if w["audio"]]
    res["options"] = [o for o in res["options"] if o["kind"] != "type" or o["words"]]
    return ok(res)


def daily(request):
    day = date(0)
    recorded = store.daily_listening_since(day)
    return ok({"day": day, "seconds": picker.DAILY_SECONDS,
               "done": any(row["day"] == day for row in recorded),
               "clips": picker.daily_listening(catalog, store, anki.recall(),
                                               {row["unit"] for row in store.daily_listening_since(date(7))})})


async def small_json(request):
    if request.headers.get("content-type", "").split(";")[0] != "application/json":
        raise ValueError("JSON request required")
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > 4096:
            raise ValueError("Request is too large")
        raw.extend(chunk)
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("Expected an object")
    return value


async def daily_finish(request):
    try:
        body = await small_json(request)
        day, video = body.get("day"), body.get("video")
        unit = catalog.by_id.get(video) if isinstance(video, str) else None
        if day not in (date(0), date(1)) or not unit or not unit.audio or (unit.duration or 0) < picker.DAILY_SECONDS:
            raise ValueError("Invalid daily listening session")
        store.finish_daily_listening(day, video, picker.DAILY_SECONDS)
    except ValueError as error:
        return JSONResponse({"error": str(error)}, status_code=400)
    return ok({"done": True})


async def reminder_settings(request):
    device = request.query_params.get("device", "")
    if not reminders.DEVICE.fullmatch(device):
        return JSONResponse({"error": "Invalid reminder device"}, status_code=400)
    if request.method == "POST":
        try:
            reminders.save(store, device, await small_json(request))
        except ValueError as error:
            return JSONResponse({"error": str(error)}, status_code=400)
    item = reminders.configuration(store, device)
    return ok({"enabled": bool(item), "time": item.get("time", reminders.DEFAULT_TIME),
               "key": reminders.public_key(STATE)})


def practiced(day, timezone):
    midnight = datetime.combine(datetime.fromisoformat(day).date(), wall_time.min, ZoneInfo(timezone))
    since = midnight.timestamp()
    return (any(row["finished"] >= since for row in store.daily_listening_since(date(2)))
            or any(row["finished"] >= since and row["seconds"] for row in store.finished())
            or anki.last_review() >= since)


async def start(request):
    body = await request.json()
    open_unit = store.open_unit()
    if open_unit:
        store.abandon(open_unit["id"])
    entry = store.start(body["unit"], body["kind"], body.get("mode"))
    return ok({"entry": entry})


async def finish(request):
    body = await request.json()
    open_unit = store.open_unit()
    if not open_unit or open_unit["id"] != body["entry"]:
        return JSONResponse({"error": "no such unit in progress"}, status_code=409)
    seconds = int(time.time() - open_unit["started"])
    words = []
    if open_unit["kind"] == "video":
        unit = catalog.by_id[open_unit["unit"]]
        seconds = min(seconds, unit.duration or seconds)
        if body.get("rating"):
            store.rate(unit.level, body["rating"])
            store.log_level(unit.id, body["rating"])
        words = catalog.new_words(unit, store.known(catalog, anki.recall()), store.introduced(), picker.NEW_WORDS)
        await run_in_threadpool(anki.introduce, words)
        store.introduce(words, unit.id)
    anki_session = None
    if open_unit["kind"] == "anki":
        # The learner's reviews reach AnkiWeb when AnkiDroid syncs.
        anki_session = await run_in_threadpool(anki.session, open_unit["started"])
        # Time in Anki is what its reviews took; the wall time since the start holds
        # whatever else came between, a whole night for a unit left open.
        seconds = anki_session["seconds"]
    if open_unit["kind"] == "type":
        seconds = min(seconds, TYPE_MAX_SECONDS)
        store.spelled(body.get("results", []))
    result = None
    if open_unit["kind"] == "vocab":
        seconds = min(seconds, TYPE_MAX_SECONDS)
        result = check.score(body.get("answers", []))
        if result["curve"]:
            store.put("vocab_threshold", result["curve"]["threshold"])
            store.put("vocab_slope", result["curve"]["slope"])
    if open_unit["kind"] == "talk":
        seconds = min(seconds, tutor.MAX_MINUTES * 60)
        if body.get("result"):
            result = tutor.parse(body["result"])
            if result["minutes"]:
                seconds = result["minutes"] * 60
            tutor.record(store, open_unit["mode"] or "voice", "voice", result, body["result"])
    store.finish(open_unit["id"], body.get("rating"), body.get("boring", False), body.get("note"),
                 seconds, words)
    return ok({"words": words, "level": store.level, "result": result, "anki": anki_session})


async def anki_progress(request):
    """The open Anki unit's progress, read from AnkiWeb: the app asks whenever the
    learner comes back to it, and finishes the unit once nothing is left to study."""
    open_unit = store.open_unit()
    if not open_unit or open_unit["kind"] != "anki":
        return JSONResponse({"error": "no Anki unit in progress"}, status_code=409)
    return ok(await run_in_threadpool(anki.session, open_unit["started"]))


def talk_prompt(request):
    return ok({"prompt": tutor.prompt(store, catalog)})


async def abandon(request):
    body = await request.json()
    store.abandon(body["entry"], skip=bool(body.get("skip")))
    return ok({})


STAT_DAYS = 28
# A round of typing or a vocabulary check left open counts for at most this long.
TYPE_MAX_SECONDS = 900


def date(k):
    return (datetime.now().date() - timedelta(days=k)).isoformat()


def activity(anki_stats, finished, daily):
    """Seconds per local date by kind (video, talk, anki) and Anki reviews, and the
    number of days in a row with any Spanish, counted back from today, or from
    yesterday while today is still empty."""
    days = {}
    for r in finished:
        day = time.strftime("%Y-%m-%d", time.localtime(r["finished"]))
        d = days.setdefault(day, {"video": 0, "talk": 0, "anki": 0, "type": 0, "vocab": 0, "reviews": 0})
        if r["kind"] in ("video", "talk", "type", "vocab"):
            d[r["kind"]] += r["seconds"] or 0
    for r in daily:
        day = r["day"]
        d = days.setdefault(day, {"video": 0, "talk": 0, "anki": 0, "type": 0, "vocab": 0, "reviews": 0})
        d["video"] += r["seconds"]
    for day, a in anki_stats["days"].items():
        d = days.setdefault(day, {"video": 0, "talk": 0, "anki": 0, "type": 0, "vocab": 0, "reviews": 0})
        d["anki"] += a["seconds"]
        d["reviews"] += a["reviews"]

    def active(k):
        d = days.get(date(k))
        return bool(d) and d["video"] + d["talk"] + d["anki"] + d["type"] + d["vocab"] > 0
    k = 0 if active(0) else 1
    streak = 0
    while active(k):
        streak, k = streak + 1, k + 1
    return days, streak


def stats(request):
    """Everything the stats view shows: level over time, time per day by kind, Anki,
    where the learner stands on the path, recent units and recurring talk errors."""
    anki_stats = anki.stats(STAT_DAYS)
    finished = store.finished()
    daily = store.daily_listening_since(date(STAT_DAYS - 1))
    days, streak = activity(anki_stats, finished, daily)
    done = store.done()
    level = store.level
    hours = lambda units: sum(u.duration or 0 for u in units) / 3600
    path = {"hours": hours(catalog.units), "watched": hours(u for u in catalog.units if u.id in done),
            "near": hours(u for u in catalog.units if u.id not in done and u.level <= level)}
    errors = {}
    for e in store.get("talk_errors", []):
        errors[e["kind"]] = errors.get(e["kind"], 0) + 1
    recent = []
    for r in reversed(finished[-15:]):
        u = catalog.by_id.get(r["unit"])
        recent.append({"kind": r["kind"], "title": u.title if u else None, "id": u.id if u else None,
                       "rating": r["rating"], "boring": bool(r["boring"]), "seconds": r["seconds"],
                       "finished": r["finished"]})
    return ok({
        "level": level,
        "level_history": store.level_history(),
        "days": [{"date": date(k), **days.get(date(k), {"video": 0, "talk": 0, "anki": 0, "type": 0, "vocab": 0, "reviews": 0})}
                 for k in range(STAT_DAYS - 1, -1, -1)],
        "totals": {
            "seconds": sum((r["seconds"] or 0) for r in finished if r["kind"] in ("video", "talk", "type", "vocab"))
                       + store.daily_listening_seconds()
                       + sum(a["seconds"] for a in anki_stats["days"].values()),
            "videos": sum(r["kind"] == "video" for r in finished),
            "talks": sum(r["kind"] == "talk" for r in finished),
            "streak": streak,
        },
        "anki": anki_stats["cards"],
        "path": path,
        "recent": recent,
        "errors": sorted(errors.items(), key=lambda x: -x[1])[:6],
        "assessments": store.assessments(),
    })


def media(request):
    """A card's recording from the collection copy's media folder."""
    folder = anki.media_dir()
    name = request.path_params["name"]
    path = Path(folder or "", name)
    if not folder or "/" in name or not path.is_file():
        return JSONResponse({"error": "no such recording"}, status_code=404)
    return FileResponse(path, headers={"Cache-Control": "max-age=31536000, immutable"})


def index(request):
    # Always revalidated, so the installed app shows a new version on its next start.
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


def manifest(request):
    return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")


def service_worker(request):
    # Served from the root so its scope covers the whole app.
    return FileResponse(STATIC / "sw.js", media_type="text/javascript")


# The MCP endpoint for the talk unit (/mcp) comes with the Starlette app the MCP SDK builds,
# whose lifespan runs the MCP sessions; the app's own routes join it.
app = tutor.make(store, catalog)
app.router.routes.extend([
    Route("/", index),
    Route("/manifest.webmanifest", manifest),
    Route("/sw.js", service_worker),
    Route("/api/state", state),
    Route("/api/daily", daily),
    Route("/api/daily/finish", daily_finish, methods=["POST"]),
    Route("/api/reminder", reminder_settings, methods=["GET", "POST"]),
    Route("/api/next", next_unit),
    Route("/api/stats", stats),
    Route("/api/talk/prompt", talk_prompt),
    Route("/api/anki/progress", anki_progress),
    Route("/api/start", start, methods=["POST"]),
    Route("/api/finish", finish, methods=["POST"]),
    Route("/api/abandon", abandon, methods=["POST"]),
    Route("/api/report", reports.page_report, methods=["POST"]),
    Route("/media/{name}", media),
    Route(oauth.METADATA, oauth.metadata),
    Route(oauth.METADATA + "/mcp", oauth.metadata),
    Mount("/static", StaticFiles(directory=STATIC)),
])
app.add_middleware(oauth.GuardMcp)
reminders.start(app, store, STATE, practiced)


class FreshCatalog:
    """Reads the catalog again before a request when a new one was published."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            catalog.refresh()
        await self.inner(scope, receive, send)


app.add_middleware(FreshCatalog)


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", 8097)))
