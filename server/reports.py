"""Reports what did not behave as expected to GlitchTip, from the server and from the
learner's pages, so a session sees it.

The DSN comes from the GlitchTip project "spanish-immersion-path", kept in a file:
SIP_GLITCHTIP_DSN_FILE when set, else the systemd credential glitchtip_spanish-immersion-path
(the service unit loads the folder of DSNs as credentials), else
~/.local/state/glitchtip/dsn/spanish-immersion-path. Without one, errors go to the log only.

The pages post what went wrong to /api/report; GlitchTip listens on its host's loopback only,
so the server passes each one on as an event of its own.
"""

import logging
import os
from pathlib import Path

import sentry_sdk
from starlette.responses import JSONResponse

PROJECT = "spanish-immersion-path"
log = logging.getLogger("reports")
# A page sends at most this much; anything longer is cut, so one broken page cannot fill the store.
MAX_TEXT = 8000


def dsn_file():
    if os.environ.get("SIP_GLITCHTIP_DSN_FILE"):
        return Path(os.environ["SIP_GLITCHTIP_DSN_FILE"])
    creds = os.environ.get("CREDENTIALS_DIRECTORY")
    if creds and (Path(creds) / f"glitchtip_{PROJECT}").exists():
        return Path(creds) / f"glitchtip_{PROJECT}"
    return Path.home() / ".local/state/glitchtip/dsn" / PROJECT


def init():
    """Starts the SDK; True when reports reach GlitchTip."""
    path = dsn_file()
    try:
        dsn = path.read_text().strip()
    except OSError as e:
        logging.basicConfig(level=logging.INFO)
        log.warning("no GlitchTip DSN at %s (%s): errors go to this log only", path, e.strerror)
        return False
    sentry_sdk.init(dsn=dsn, environment=os.environ.get("SIP_ENVIRONMENT", "production"),
                    send_default_pii=False, traces_sample_rate=0)
    return True


async def page_report(request):
    """One thing that went wrong in a page: {kind, message, stack, url}."""
    try:
        body = await request.json()
    except ValueError:
        return JSONResponse({"error": "no JSON"}, status_code=400)
    if not isinstance(body, dict) or not body.get("message"):
        return JSONResponse({"error": "a report needs a message"}, status_code=400)
    text = {k: str(body.get(k, ""))[:MAX_TEXT] for k in ("kind", "message", "stack", "url")}
    # info, since the SDK sends every error-level log line as an event of its own.
    log.info("page: %s: %s at %s", text["kind"], text["message"], text["url"])
    with sentry_sdk.new_scope() as scope:
        scope.set_tag("side", "page")
        scope.set_tag("kind", text["kind"] or "error")
        scope.set_context("page", {"url": text["url"], "stack": text["stack"],
                                   "user_agent": request.headers.get("user-agent", "")})
        sentry_sdk.capture_message(f"page {text['kind'] or 'error'}: {text['message']}", level="error")
    return JSONResponse({"ok": True})
