import json
import tempfile
import unittest
from pathlib import Path

from app.backup import create_backup, restore_backup
from app.events import EventBus
from app.execution_ledger import ExecutionLedger, profile_identity
from app.models import Profile
from app.profile_import import ImportChanged, check_new_target, stage_import
from app.profile_portable import export_template
from app.schedule_snapshots import make_snapshot, validate_snapshots
from app.storage import ProfileStore


class UnicodeProfileTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = ProfileStore(self.base / "data" / "profiles")

    def test_chinese_profile_transfer_copy_and_restored_bindings(self):
        name, target = "官服.早班-Ａ_2", "备用号"
        profile = Profile(name=name, tasks=[{"id": "fight", "type": "Fight", "params": {"stage": "1-7"}}])
        tag = self.store.save_versioned(profile, expected=None)
        loaded, revision = self.store.load_versioned(name)
        self.assertEqual((loaded.name, revision), (name, tag))
        loaded.display_name = "主账号"
        tag = self.store.save_versioned(loaded, expected=revision)
        self.assertEqual(self.store.catalog()["display_names"], {name: "主账号"})

        document = export_template(loaded.model_dump(mode="json", exclude_none=True))["document"]
        plan = stage_import(json.dumps(document), target, "", builtins=[])
        dest_tag = self.store.save_versioned(Profile.model_validate(plan.profile), expected=None)
        self.store.copy_task(name, target, "fight", source_etag=tag, target_etag=dest_tag, position=1)
        self.assertEqual([task.params["stage"] for task in self.store.load(target).tasks], ["1-7", "1-7"])

        root = self.store.root.parent
        key, record = make_snapshot(0, loaded.model_dump(mode="json", exclude_none=True))
        slot = {"profile_name": name, "snapshot_id": key, "enabled": True}
        schedule = {"slots": [slot], "_snapshots": {key: record}}
        (root / "scheduler.json").write_text(json.dumps(schedule), encoding="utf-8")
        ledger = {"profiles": {profile_identity(profile): {"inventory": {"3001": 5}}}}
        (root / "execution_ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
        archive, restored = self.base / "backup.zip", self.base / "restored"
        self.assertEqual(create_backup(root, archive), 4)
        self.assertEqual(restore_backup(archive, restored), 4)
        store = ProfileStore(restored / "profiles")
        self.assertEqual(store.list_names(), sorted([name, target]))
        saved = json.loads((restored / "scheduler.json").read_bytes())
        validate_snapshots(saved["slots"], saved["_snapshots"])
        self.assertEqual(saved["slots"][0]["profile_name"], name)
        self.assertFalse(saved["slots"][0]["enabled"])
        with self.assertRaises(ImportChanged):
            check_new_target(name, existing=[], scheduled=[saved["slots"][0]["profile_name"]])
        history = ExecutionLedger(restored / "execution_ledger.json", EventBus())
        self.assertEqual(history.snapshot(store.load(name))["inventory"], {"3001": 5})
        self.assertEqual(history.snapshot(store.load(target)), {})
