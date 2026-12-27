"""Small untrusted ledger projections, without starting an adapter."""
import unittest
from app.run_summary import summarize_run


class RunSummaryTest(unittest.TestCase):
    def test_projection_bounds_unknown_costs_and_untrusted_fields(self):
        key = 'd' * 32
        row = dict(run_id=key, battles=True, rounds=-1, sanity=12, stars=4, stage='<script>',
                   uncertain_rounds=True, drops={'30012':dict(name='<script>', quantity=3),
                   'bad/path':dict(name='secret', quantity=10), '3':dict(quantity=True)})
        result = summarize_run(dict(reports=[row], progress={'secret':'raw'}), key)
        item, = result['fights']
        for field in ('battles', 'rounds', 'stars', 'stage', 'stone'):
            self.assertIsNone(item[field])
        self.assertEqual(item['sanity'], 12)
        self.assertFalse(item['sanity_known'])
        self.assertTrue(item['partial'] and item['uncertain_rounds'])
        self.assertEqual(item['drops'], [dict(name='30012', quantity=3)])
        self.assertNotRegex(str(result), 'script|secret|raw|path')

    def test_last_twelve_segments_and_twenty_materials_only(self):
        key = 'e' * 32
        drops = {str(i):dict(name='材料', quantity=i+1) for i in range(30)}
        reports = [dict(run_id=key, stage=f'X-{i}', drops=drops) for i in range(16)]
        result = summarize_run(dict(reports=reports), key)
        self.assertEqual(result['omitted'], 4)
        self.assertEqual([s['stage'] for s in result['fights']], [f'X-{i}' for i in range(4,16)])
        self.assertTrue(all(s['partial'] and len(s['drops']) == 20 for s in result['fights']))
        self.assertIsNone(result['recruit'])
