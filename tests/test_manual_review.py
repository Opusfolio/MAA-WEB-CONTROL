import json
import unittest
from dataclasses import replace

from app.manual_review import ManualPlanChanged, ManualReview


class Record(dict):
    def model_dump(self, *, mode):
        return dict(self)


class ManualReviewTests(unittest.TestCase):
    def setUp(self):
        self.review = ManualReview('"etag"', {"scope": "single", "anchor": "f", "post_action": None,
                                             "profile": {"adb": "private-adb"}}, ["仅本次调整"])
        self.data = dict(preview={"game_day": "2026-12-24", "rows": [{"status": "conditional"}]},
                         calls=[Record(type="Fight", params={"stage": "1-7", "report": "private-id"})],
                         action=Record(type="run_command", command="private-command"))
        self.response = self.review.describe(**self.data)
        self.start = replace(self.review, expected=self.response["plan_id"])

    def test_plan_description_not_authorization_and_does_not_disclose_inputs(self):
        self.assertNotIn("private-", json.dumps(self.response))
        self.assertTrue(self.response["can_run"])
        self.assertRegex(self.response["plan_id"], r"^[a-f0-9]{64}$")
        with self.assertRaises(ManualPlanChanged):
            self.review.verify(self.response)
        self.start.verify(self.start.describe(**self.data))

    def test_changed_command_day_effective_calls_scope_or_source_requires_a_fresh_review(self):
        for key, value in (("action", Record(type="run_command", command="changed")),
                           ("calls", [Record(type="Fight", params={"stage": "2-1"})]),
                           ("preview", {**self.data["preview"], "game_day": "2026-12-25"})):
            with self.subTest(key=key), self.assertRaises(ManualPlanChanged):
                self.start.verify(self.start.describe(**{**self.data, key: value}))
        for changed in (replace(self.start, source_etag='"other"'), replace(self.start, changes=[]),
                        replace(self.start, request={**self.start.request, "scope": "from"})):
            with self.assertRaises(ManualPlanChanged):
                changed.verify(changed.describe(**self.data))

    def test_no_ready_or_conditional_rows_cannot_start_even_with_matching_digest(self):
        for empty in ({"calls": []}, {"preview": {"rows": [{"status": "skipped"}]}}, {"preview": {"rows": []}}):
            data = self.review.describe(**{**self.data, **empty})
            self.assertFalse(data["can_run"])
            with self.assertRaises(ManualPlanChanged):
                replace(self.review, expected=data["plan_id"]).verify(data)
