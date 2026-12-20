import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from server import call


class DrainTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "drain.json"
        self.enterContext(patch.dict(os.environ, SIP_STATE=tmp.name, SIP_RELEASE_REV="a" * 40))

    async def test_report_lease_failure_once_until_recovery(self):
        with patch.object(call, "draining", side_effect=[call.LeaseError("unsafe drain lease")] * 42 +
                          [PermissionError(), False, call.LeaseError("unsafe drain lease"), False]):
            with self.assertLogs("server.call", level="ERROR") as events:
                for _ in range(43):
                    self.assertEqual((await call.release_status(None)).status_code, 503)
                self.assertFalse(call.admission_closed())
                self.assertIsNone(call.admission_closed())
                self.assertFalse(call.admission_closed())
            self.assertEqual(len(events.records), 3)
            self.assertIn("unsafe drain lease", events.output[0])
            self.assertIn("PermissionError", events.output[1])
            self.assertEqual(events.output[0], events.output[2])

    def test_admission_mount(self):
        with patch.dict(os.environ, SIP_ADMISSION_DIR=str(self.path.parent)):
            with self.assertRaises(ValueError):
                call.draining()
            with patch.object(os, "fstatvfs", return_value=type("Mount", (), {"f_flag": os.ST_RDONLY})):
                self.assertFalse(call.draining())
                self.path.write_text('{"expires_at": 2000}')
                with patch.object(call.time, "time", return_value=1000):
                    self.assertTrue(call.draining())
                self.path.chmod(0o666)
                with self.assertRaises(ValueError):
                    call.draining()

    async def test_unavailable_state_rejects_before_accept(self):
        for state in ("missing", "bad lease", "symlink", "fifo"):
            with self.subTest(state=state), self.assertLogs("server.call", level="ERROR"):
                self.path.unlink(missing_ok=True)
                os.environ["SIP_STATE"] = str(self.path.parent)
                if state == "missing":
                    os.environ["SIP_STATE"] = str(self.path.parent / "missing")
                elif state == "bad lease":
                    self.path.write_text("invalid")
                elif state == "symlink":
                    self.path.symlink_to("missing")
                else:
                    os.mkfifo(self.path)
                ws = AsyncMock(headers={"origin": "http://localhost", "host": "localhost"})
                ws.url.scheme = "ws"
                await call.talk(ws)
                ws.accept.assert_not_awaited()
                ws.close.assert_awaited_once()
                self.assertEqual((await call.release_status(None)).status_code, 503)

    @unittest.skipUnless(os.getuid() == 0, "run in an unprivileged user namespace for root-owned leases")
    async def test_lease_at_accept_boundary_and_cancellation(self):
        entered = asyncio.Event()
        async def hold():
            entered.set()
            await asyncio.Future()

        ws = AsyncMock(headers={"origin": "http://localhost", "host": "localhost"})
        ws.url.scheme = "ws"
        ws.accept.side_effect = hold
        task = asyncio.create_task(call.talk(ws))
        await asyncio.wait_for(entered.wait(), 2)
        try:
            self.path.write_text('{"expires_at": 2000.5}')
            with patch.object(call.time, "time", return_value=2000):
                response = await call.release_status(None)
                self.assertEqual(json.loads(response.body), {
                    "source_sha": "a" * 40, "asset_revision": call.REVISION,
                    "active_websockets": 1, "draining": True})
                await call.talk(ws)
                ws.accept.assert_awaited_once()
                ws.close.assert_awaited_once()
            with patch.object(call.time, "time", return_value=2000.5):
                self.assertFalse(call.draining())
        finally:
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertFalse(call.connections)

    @unittest.skipUnless(os.getuid() == 0, "requires root-owned fixture")
    def test_bad_expiries(self):
        for data in ('{"expires_at":1,"expires_at":0}', '{"expires_at":true}',
                     '{"expires_at":NaN}', '{"expires_at":1e9999}', '{}', ' ' * 4097):
            self.path.write_text(data)
            with self.assertRaises(ValueError):
                call.draining()
        self.path.write_text('{"expires_at":0}')
        self.path.chmod(0o666)
        with self.assertRaises(ValueError):
            call.draining()
