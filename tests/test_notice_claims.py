import hashlib
import json
import stat
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.notice_claims import NoticeClaimError, NoticeClaims


IDENTITY = "a1" * 32
RUN = "bc" * 16
DAY = "2026-11-10"
NOW = datetime(2026, 11, 10, 20, 0, 0, 123456, tzinfo=timezone.utc)


class NoticeClaimsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "claims.json"
        self.claims = NoticeClaims(self.path)

    def test_reserve_before_attempt_and_never_retry_failed_send(self):
        self.assertFalse(self.path.exists())
        self.assertTrue(self.claims.claim("daily", IDENTITY, DAY, NOW))
        # A crash or a failed delivery here must not reopen the reservation.
        saved = self.path.read_bytes()
        with patch("app.notice_claims._replace_bytes") as write:
            for store in (self.claims, NoticeClaims(self.path)):
                self.assertFalse(store.claim("daily", IDENTITY.upper(), DAY, NOW + timedelta(days=30)))
            write.assert_not_called()
        self.assertEqual(self.path.read_bytes(), saved)

    def test_separate_kinds_identities_and_keys_persist_only_as_digests(self):
        requests = [("daily", IDENTITY, DAY), ("daily", IDENTITY, "2026-11-09"),
                    ("daily", "d" * 64, DAY), ("quiet", IDENTITY, RUN),
                    ("anomaly", IDENTITY, RUN), ("dispatch", IDENTITY, RUN),
                    ("dispatch", IDENTITY, "f" * 32)]
        for args in requests:
            self.assertTrue(self.claims.claim(*args, NOW))
        restarted = NoticeClaims(self.path)
        raw = self.path.read_text(encoding="ascii")
        expected = set()
        for args in requests:
            self.assertFalse(restarted.claim(*args, NOW))
            expected.add(hashlib.sha256(":".join(args).encode("ascii")).hexdigest())
            for part in args:
                self.assertNotIn(part, raw)
        self.assertEqual(set(json.loads(raw)["claims_us"]), expected)

    def test_quiet_only_renews_in_place_after_full_interval_even_across_restart(self):
        self.assertTrue(self.claims.claim("quiet", IDENTITY, RUN, NOW))
        saved = self.path.read_bytes()
        store = NoticeClaims(self.path)
        due = NOW + timedelta(minutes=2)
        self.assertFalse(store.claim("quiet", IDENTITY, RUN, due - timedelta(microseconds=1), quiet_repeat_minutes=2))
        for kind, interval in [("anomaly", 1), ("quiet", True), ("quiet", -1), ("quiet", 11452)]:
            with self.assertRaises(NoticeClaimError):
                store.claim(kind, IDENTITY, RUN, due, quiet_repeat_minutes=interval)
        self.assertEqual(self.path.read_bytes(), saved)
        with ThreadPoolExecutor(4) as workers:
            attempts = list(workers.map(lambda _: store.claim("quiet", IDENTITY, RUN, due, quiet_repeat_minutes=2),
                                        range(8)))
        self.assertEqual(sum(attempts), 1)
        self.assertEqual(len(json.loads(self.path.read_bytes())["claims_us"]), 1)
        self.assertFalse(store.claim("quiet", IDENTITY, RUN, due + timedelta(days=1)))

    def test_threads_only_one_winner_per_key_no_lost_writes(self):
        runs = [f"{i:032x}" for i in range(8)]
        with ThreadPoolExecutor(max_workers=8) as workers:
            results = list(workers.map(lambda run: self.claims.claim("quiet", IDENTITY, run, NOW), runs * 6))
        self.assertEqual(sum(results), len(runs))
        restarted = NoticeClaims(self.path)
        for run in runs:
            self.assertFalse(restarted.claim("quiet", IDENTITY, run, NOW))

    def test_invalid_inputs_do_not_touch_storage(self):
        cases = [(kind, IDENTITY, RUN, NOW) for kind in ("", "Daily", "unknown", None)]
        cases += [("quiet", identity, RUN, NOW) for identity in (None, "user", "a" * 63, "g" * 64, "a" * 65)]
        cases += [("daily", IDENTITY, day, NOW) for day in
                  (None, "20261110", "2026-1-01", "2026-02-29", "2026-W46-2", "2026-11-10\n", RUN)]
        cases += [(kind, IDENTITY, key, NOW) for kind in ("quiet", "anomaly", "dispatch")
                  for key in (None, DAY, RUN.upper(), "g" * 32, RUN[:-1], RUN + "0")]
        cases += [("daily", IDENTITY, DAY, now) for now in
                  (None, DAY, NOW.replace(tzinfo=None), NOW.astimezone(timezone(timedelta(hours=8))))]
        with patch("app.notice_claims._read_local") as read:
            for args in cases:
                with self.subTest(args=args), self.assertRaises(NoticeClaimError):
                    self.claims.claim(*args)
            read.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    @patch("app.notice_claims._MAX_CLAIMS", 2)
    def test_refuse_full_store_until_only_expired_entry_can_be_evicted(self):
        self.assertTrue(self.claims.claim("daily", IDENTITY, DAY, NOW))
        self.assertTrue(self.claims.claim("quiet", IDENTITY, RUN, NOW + timedelta(days=1)))
        saved = self.path.read_bytes()
        expiry = NOW + timedelta(days=31)
        before = expiry - timedelta(microseconds=1)
        self.assertFalse(self.claims.claim("daily", IDENTITY, DAY, before))
        with self.assertRaises(NoticeClaimError):
            self.claims.claim("anomaly", IDENTITY, RUN, before)
        self.assertEqual(self.path.read_bytes(), saved)
        self.assertTrue(self.claims.claim("anomaly", IDENTITY, RUN, expiry))
        self.assertFalse(NoticeClaims(self.path).claim("quiet", IDENTITY, RUN, expiry))

    def test_rollback_after_retention_and_restart_cannot_replay_pruned_key(self):
        self.assertTrue(self.claims.claim("daily", IDENTITY, DAY, NOW))
        later = NOW + timedelta(days=40)
        self.assertTrue(self.claims.claim("quiet", IDENTITY, RUN, later))
        saved = self.path.read_bytes()
        self.assertEqual(len(json.loads(saved)["claims_us"]), 1)
        for store in (self.claims, NoticeClaims(self.path)):
            with self.assertRaises(NoticeClaimError):
                store.claim("daily", IDENTITY, DAY, NOW)
            self.assertFalse(store.claim("quiet", IDENTITY, RUN, NOW))
        self.assertEqual(self.path.read_bytes(), saved)

    def test_damaged_files_never_reinitialized_or_rewritten(self):
        self.assertTrue(self.claims.claim("daily", IDENTITY, DAY, NOW))
        valid = self.path.read_bytes()
        digest, stamp = next(iter(json.loads(valid)["claims_us"].items()))
        cases = (b"", b"\xff", b"{}", b"[]", b"{", b"[" * 2000, b" " * (1024 * 1024 + 1),
                 valid.replace(b'"version": 1', b'"version": 2'),
                 valid.replace(b'"version": 1', b'"version": 1, "version": 1'),
                 valid.replace(digest.encode(), b"e" * 64),
                 valid.replace(str(stamp).encode(), str(stamp + 1).encode()),
                 valid.replace(str(stamp).encode(), b"true"))
        for damaged in cases:
            with self.subTest(prefix=damaged[:60]):
                self.path.write_bytes(damaged)
                with self.assertRaises(NoticeClaimError):
                    NoticeClaims(self.path).claim("quiet", IDENTITY, RUN, NOW)
                self.assertEqual(self.path.read_bytes(), damaged)

    def test_live_store_refuses_disappearance_or_reversion(self):
        self.assertTrue(self.claims.claim("daily", IDENTITY, DAY, NOW))
        old = self.path.read_bytes()
        self.assertTrue(self.claims.claim("quiet", IDENTITY, RUN, NOW))
        self.path.write_bytes(old)
        with self.assertRaises(NoticeClaimError):
            self.claims.claim("quiet", IDENTITY, RUN, NOW)
        self.assertEqual(self.path.read_bytes(), old)
        self.path.unlink()
        with self.assertRaises(NoticeClaimError):
            self.claims.claim("quiet", IDENTITY, RUN, NOW)
        self.assertFalse(self.path.exists())

    def test_atomic_write_failure_preserves_file_and_does_not_grant_claim(self):
        self.assertTrue(self.claims.claim("daily", IDENTITY, DAY, NOW))
        saved = self.path.read_bytes()
        with patch("app.storage._replace_with_retry", side_effect=OSError("private-path")):
            with self.assertRaises(NoticeClaimError) as error:
                self.claims.claim("anomaly", IDENTITY, RUN, NOW)
        self.assertNotIn("private-path", str(error.exception))
        self.assertEqual(self.path.read_bytes(), saved)
        self.assertEqual(list(self.root.iterdir()), [self.path])
        self.assertFalse(self.claims.claim("daily", IDENTITY, DAY, NOW))
        self.assertTrue(self.claims.claim("anomaly", IDENTITY, RUN, NOW))

    def test_unsafe_paths_are_rejected_before_opening(self):
        self.assertTrue(self.claims.claim("daily", IDENTITY, DAY, NOW))
        hardlink = self.root / "linked.json"
        hardlink.hardlink_to(self.path)
        for path in (self.root, hardlink, self.root / "missing" / ".." / "claims.json",
                     self.root / "claims.json:stream", self.root / "name."):
            with self.subTest(path=path), patch.object(Path, "open") as opened:
                with self.assertRaises(NoticeClaimError):
                    NoticeClaims(path).claim("quiet", IDENTITY, RUN, NOW)
                opened.assert_not_called()
        self.assertCountEqual(self.root.iterdir(), [self.path, hardlink])

    def test_refuse_reparse_parent_or_symlink_even_if_target_missing(self):
        lstat = Path.lstat
        for unsafe, mode, flags in ((self.root, stat.S_IFDIR, stat.FILE_ATTRIBUTE_REPARSE_POINT),
                                    (self.path, stat.S_IFLNK, 0)):
            def fake_stat(path):
                if path == unsafe:
                    return SimpleNamespace(st_mode=mode, st_file_attributes=flags)
                return lstat(path)

            with self.subTest(path=unsafe), patch.object(Path, "lstat", fake_stat):
                with self.assertRaises(NoticeClaimError):
                    self.claims.claim("daily", IDENTITY, DAY, NOW)
        self.assertFalse(self.path.exists())
