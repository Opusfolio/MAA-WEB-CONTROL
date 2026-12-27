"""Offline Node tests for both current and archived infrastructure receipts."""
import shutil
import subprocess
import unittest
from pathlib import Path


@unittest.skipUnless(shutil.which('node'), 'node is not available')
class InfrastReviewTests(unittest.TestCase):
    def check(self, body):
        root = Path(__file__).resolve().parents[1]
        script = (root / 'web/views/tools/infrastReview.js').read_text(encoding='utf-8') + '''
const assert = require('node:assert/strict');
const room = {facility:'Mfg', index:0, visits:2, operators:1, confirms:2, elapsed_ms:3400, issues:['group','staff','product']};
const signal = {facility:'Reception', errors:3, recovered:2};
const data = {plan_index:0, rooms:[room, {...room,facility:'Dorm',issues:[],elapsed_ms:null}], process:[signal], truncated:false};
'''
        result = subprocess.run(['node', '-'], input=script + body, encoding='utf-8', capture_output=True, cwd=root, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_signals_duration_summary_and_fresh_projection(self):
        self.check('''
const p = projectInfrast(data);
assert.deepEqual(p, data);
room.issues.length = 0;
signal.errors = 10;
const text = infrastBrief(p), html = renderInfrastReview(p).replace(/<[^>]*>/g, '');
assert(!text.includes('<'));
for (const term of ['派发班次 #1','2 间','进房 4 次','排班 2 次','确认信号 4 次','1 间需核对','异常 1 次待核对']) {
  assert(text.includes(term), text);
}
for (const term of ['累计耗时最长：制造站 01','3.4 秒','宿舍 01 · 耗时未知','会客室','可能已恢复','未见对应子链完成',
                    '可用干员不足','编组匹配失败','产品不符','不代表换班成功']) assert(html.includes(term), html);
assert(infrastBrief({...p, truncated:true}).includes('部分回执未计入'));
''')

    def test_reject_unknown_values_extra_fields_duplicates_and_malformed_types(self):
        self.check('''
const bad = [null, [], {}, {...data,raw:'private'}, {...data,plan_index:-1}, {...data,truncated:1},
  {...data,rooms:[room,room]}, {...data,process:[signal,signal]}, {...data,process:[{...signal,recovered:4}]},
  {...data,process:[{...signal,facility:'unknown'}]}, {...data,rooms:[],process:[]}];
for (const patch of [{facility:'constructor'},{facility:'<img>'},{index:false},{visits:0},{confirms:10000},
                     {elapsed_ms:-1},{operators:1.5},{issues:['group','group']},{issues:['<script>']},{names:[]}]) {
  bad.push({...data,rooms:[{...room,...patch}]});
}
for (const v of bad) {
  assert.equal(projectInfrast(v), null);
  assert.equal(renderInfrastReview(v), '');
  assert.equal(infrastBrief(v), '');
}
''')
