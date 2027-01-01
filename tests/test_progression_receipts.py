import unittest

from app.progression_receipts import ProgressionReceipt, read_growth_runs


class GrowthReceiptTest(unittest.TestCase):
    def setUp(self):
        self.target = dict(name="甲", role="Caster", elite=2, skill_level=7, skill_mastery=[2, 3, 3])
        self.other = dict(name="甲", role="Warrior", elite=1)
        self.base = dict(name="甲", role="Caster", result="Success", result_detail="Completed")
        self.row = dict(name="甲", role="Caster", elite=2)
        self.summary = dict(success=1, failed=0, skipped=0, finished=[self.row])

    def test_mixed_result_and_training_are_not_completed_levels(self):
        chain = ProgressionReceipt([self.target, self.other])
        for edit in (dict(elite=2), dict(skill_level=7, result_detail="AlreadySatisfied"),
                     dict(skill_mastery=[3, 0, 0], result_detail="AlreadySatisfied"),
                     dict(skill_mastery=[0, 1, 0], result_detail="PrerequisiteTraining"),
                     dict(role="Warrior", result="Failed", result_detail="ResourceInsufficient")):
            chain.observe("OperProgressDetail", {**self.base, **edit})
        chain.observe("OperProgressSummary", dict(success=4, failed=1, skipped=0,
                      finished=[dict(self.row, skill_level=7, skill_mastery=[3, 1, 0])]))
        result = chain.result()
        self.assertEqual(result["cleared"], [(0, "elite"), (0, "skill_level"), (0, "0")])
        self.assertEqual((result["training"], result["total"]), (1, 6))

    def test_contradictory_summary_or_duplicate_evidence_never_authorizes(self):
        for changes in (dict(success=True), dict(skipped=1), dict(finished=[]),
                        dict(finished=[self.other]), dict(finished=[self.row, self.row]),
                        dict(finished=[dict(self.row, elite=1)]), dict(finished=[dict(self.row, elite=True)]),
                        dict(finished=[dict(self.row, extra="unexpected")])):
            chain = ProgressionReceipt([self.target, self.other])
            chain.observe("OperProgressDetail", dict(self.base, elite=2))
            chain.observe("OperProgressSummary", {**self.summary, **changes})
            self.assertIsNone(chain.result())
        for extra in ("OperProgressDetail", "OperProgressSummary"):
            chain = ProgressionReceipt([self.target])
            chain.observe("OperProgressDetail", dict(self.base, elite=2))
            chain.observe("OperProgressSummary", self.summary)
            chain.observe(extra, self.summary)
            self.assertIsNone(chain.result())

    def test_malformed_duplicate_and_legacy_actions_do_not_promote(self):
        for edit in (dict(result_detail=None), dict(skill_level=7), dict(elite=True), dict(role="Warrior")):
            chain = ProgressionReceipt([self.target])
            chain.observe("OperProgressDetail", {**self.base, "elite": 2, **edit})
            chain.observe("OperProgressSummary", self.summary)
            self.assertIsNone(chain.result())
        chain = ProgressionReceipt([self.target])
        for _ in range(2):
            chain.observe("OperProgressDetail", dict(self.base, elite=2))
        chain.observe("OperProgressSummary", dict(self.summary, success=2))
        self.assertIsNone(chain.result())

    def test_automatic_role_must_be_consistent(self):
        chain = ProgressionReceipt([dict(name="甲", elite=2, skill_level=7)])
        chain.observe("OperProgressDetail", dict(self.base, elite=2))
        chain.observe("OperProgressDetail", dict(self.base, role="Warrior", skill_level=7))
        chain.observe("OperProgressSummary", dict(self.summary, success=2))
        self.assertIsNone(chain.result())

    def test_restored_totals_are_bounded_and_never_restore_authority(self):
        row = dict(run_id="a"*32, verified=True, total=1, reached=1, training=0, plans=[self.target])
        self.assertEqual(len(read_growth_runs([row] * 101)), 100)
        self.assertNotIn("plans", read_growth_runs([row])[0])
        self.assertFalse(read_growth_runs([dict(row, reached=True)])[0]["verified"])
        self.assertFalse(read_growth_runs([dict(row, run_id="invalid")]))
