import json
import tempfile
import unittest
from pathlib import Path

from app.default_profiles import build_default_profiles
from app.models import Profile, TaskDefinition
from app.storage import ProfileConflict, ProfileStore


class ProfileStoreTest(unittest.TestCase):
    def test_cleanup_only_changes_verified_targets_in_the_original_file(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProfileStore(Path(directory))
            path = store.root / "daily.json"
            raw = dict(name="daily", extension={"external": 1}, tasks=[
                dict(id="start", type="StartUp", params={"auto_detect": True}),
                dict(id="t", type="OperProgress", extension=True,
                     params=dict(remove_finished=True, plans=[dict(name="甲", elite=2), dict(name="乙", elite=1)]))])
            path.write_text(json.dumps(raw), encoding="utf-8")
            revision = store.load_versioned("daily")[1]
            receipts = {"t": dict(plans=raw["tasks"][1]["params"]["plans"], cleared=[(0, "elite")])}
            result = store.prune_growth("daily", revision, receipts)
            self.assertEqual((result["removed"], result["disabled"]), (1, 0))
            with self.assertRaises(ProfileConflict):
                store.prune_growth("daily", revision, receipts)
            raw["tasks"][1]["params"]["plans"].pop(0)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), raw)

    def test_save_and_load_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProfileStore(Path(directory))
            profile = Profile(name="daily", tasks=[TaskDefinition(id="award", type="Award")])

            store.save(profile)
            loaded = store.load("daily")

            self.assertEqual(loaded.name, "daily")
            self.assertEqual(loaded.tasks[0].type, "Award")

    def test_rejects_path_like_name(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProfileStore(Path(directory))

            with self.assertRaises(ValueError):
                store.load("../bad")

    def test_ensure_defaults_creates_missing_profiles_without_overwriting(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProfileStore(Path(directory))
            existing = Profile(
                name="daily-shoucai",
                description="custom",
                tasks=[TaskDefinition(id="award", type="Award", params={"orundum": True})],
                hidden_builtins=["fight"],
            )
            store.save(existing)
            path = Path(directory) / "daily-shoucai.json"
            previous = path.read_bytes()

            created = store.ensure_defaults(build_default_profiles())

            self.assertEqual(created, ["daily-shualizhi"])
            self.assertEqual(store.ensure_defaults(build_default_profiles()), [])
            self.assertEqual(path.read_bytes(), previous)
            self.assertEqual(store.load("daily-shoucai"), existing)
            self.assertEqual(store.load("daily-shualizhi"), build_default_profiles()[1])
            self.assertEqual(store.list_names(), ["daily-shoucai", "daily-shualizhi"])


if __name__ == "__main__":
    unittest.main()
