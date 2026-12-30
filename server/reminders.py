"""Device subscriptions and the daily Web Push send window."""

import asyncio
import base64
import logging
import os
import re
from contextlib import asynccontextmanager, suppress
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

log = logging.getLogger(__name__)
DEFAULT_TIME = "18:00"
KEY = "daily_reminders"
HOSTS = {"fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com"}
DEVICE = re.compile(r"[a-f0-9-]{36}")
TIME = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")


def public_key(state):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    path = state / "web-push.pem"
    if not path.exists():
        key = ec.generate_private_key(ec.SECP256R1())
        pending = path.with_suffix(".pending")
        with open(pending, "wb", opener=_private_file) as file:
            file.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption()))
        pending.replace(path)
    key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    raw = key.public_key().public_bytes(serialization.Encoding.X962,
                                        serialization.PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _private_file(path, flags):
    return os.open(path, flags, 0o600)


def configuration(store, device):
    return store.get(KEY, {}).get(device, {})


def save(store, device, body):
    devices = store.get(KEY, {})
    if not DEVICE.fullmatch(device):
        raise ValueError("Invalid reminder device")
    if body.get("enabled") is False:
        devices.pop(device, None)
        store.put(KEY, devices)
        return
    when, timezone = body.get("time"), body.get("timezone")
    subscription = body.get("subscription")
    if not isinstance(when, str) or not TIME.fullmatch(when) or not isinstance(timezone, str):
        raise ValueError("Invalid reminder time")
    try:
        ZoneInfo(timezone)
    except (ValueError, ZoneInfoNotFoundError):
        raise ValueError("Invalid reminder timezone") from None
    if not isinstance(subscription, dict):
        raise ValueError("Missing push subscription")
    endpoint, keys = subscription.get("endpoint"), subscription.get("keys")
    parsed = urlsplit(endpoint if isinstance(endpoint, str) else "")
    if (parsed.scheme != "https" or parsed.netloc not in HOSTS or not parsed.path.startswith("/")
            or not isinstance(keys, dict)
            or not all(isinstance(keys.get(k), str) and re.fullmatch(r"[A-Za-z0-9_-]{20,100}", keys[k])
                       for k in ("auth", "p256dh"))):
        raise ValueError("Unsupported push subscription")
    if device not in devices and len(devices) >= 8:
        raise ValueError("Reminder device limit reached")
    old = devices.get(device, {})
    devices[device] = {"time": when, "timezone": timezone, "subscription": {"endpoint": endpoint, "keys": {"auth": keys["auth"], "p256dh": keys["p256dh"]}},
                       "attempted": old.get("attempted")}
    store.put(KEY, devices)


def due(item, now):
    local = now.astimezone(ZoneInfo(item["timezone"]))
    day = local.date().isoformat()
    hour, minute = map(int, item["time"].split(":"))
    scheduled = local.replace(hour=hour, minute=minute, second=0, microsecond=0, fold=0)
    late = now.timestamp() - scheduled.timestamp()
    return day if 0 <= late < 900 and item.get("attempted") != day else None


def send(item, key, day):
    from requests import Session
    from pywebpush import WebPushException, webpush

    class PushSession(Session):
        def send(self, request, **kwargs):
            return super().send(request, **{**kwargs, "allow_redirects": False})

    with PushSession() as session:
        try:
            response = webpush(item["subscription"], data=day, vapid_private_key=str(key),
                               vapid_claims={"sub": os.environ["SIP_PUBLIC_URL"]}, ttl=900,
                               timeout=8, requests_session=session)
            if not 200 <= response.status_code < 300:
                raise RuntimeError(f"Push service returned HTTP {response.status_code}")
        except WebPushException as error:
            status = getattr(error.response, "status_code", None)
            if status in (404, 410):
                return False
            raise RuntimeError(f"Push service returned HTTP {status}") from None
    return True


async def run(store, state, practiced):
    while True:
        try:
            now = datetime.now().astimezone()
            for device, item in store.get(KEY, {}).items():
                day = due(item, now)
                if not day:
                    continue
                # Claim before sending so a timeout or restart cannot repeat a phone alert.
                devices = store.get(KEY, {})
                devices[device] = {**item, "attempted": day}
                store.put(KEY, devices)
                if practiced(day, item["timezone"]):
                    continue
                try:
                    valid = await asyncio.to_thread(send, item, state / "web-push.pem", day)
                except Exception as error:
                    log.error("Daily reminder delivery failed: %s", type(error).__name__)
                    continue
                if not valid:
                    devices = store.get(KEY, {})
                    if devices.get(device, {}).get("subscription") == item["subscription"]:
                        devices.pop(device)
                        store.put(KEY, devices)
        except Exception:
            log.exception("Daily reminder check failed")
        await asyncio.sleep(30)


def start(app, store, state: Path, practiced):
    original = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(app):
        async with original(app) as data:
            task = asyncio.create_task(run(store, state, practiced))
            try:
                yield data
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    app.router.lifespan_context = lifespan
