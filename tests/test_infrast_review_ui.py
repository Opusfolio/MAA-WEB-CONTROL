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

    def test_layout_diagnosis_without_rooms_is_bounded_and_separate_from_shift_receipts(self):
        self.check('''
const failed = {plan_index:null, rooms:[], process:[], truncated:false, layout_failed_attempts:3};
const html = renderInfrastReview(failed, 'failed');
assert(html.includes('基建设施布局识别失败（尝试 3 次）'));
assert(html.includes('缩放是否正常'));
assert(!html.includes('宿舍') && !html.includes('更换助理'));
assert(!infrastBrief({...failed,layout_failed_attempts:0}).includes('尝试'));
for (const bad of [true, -1, 100, 1.5, null, '3','<img>']) {
  assert.equal(projectInfrast({...failed, layout_failed_attempts:bad}),null);
}
''')

    def test_missing_dorm_and_assistant_error_are_distinct(self):
        self.check('''
data.planned = {Dorm:['keep','skip','auto','roster']};
data.rooms[1].index = 2;
data.assistant = 'failed';
const html = renderInfrastReview(data);
assert(html.includes('宿舍 4 未见换班确认'));
assert(html.includes('更换助理失败'));
assert(!infrastBrief(data, 'running').includes('未见换班确认'));
assert(!html.includes('宿舍 3 未见换班确认'));
data.rooms.push({...data.rooms[1],index:3,confirms:0,kept:'candidates_working'});
assert(!infrastBrief(data).includes('未见换班确认'));
assert.equal(projectInfrast({...data, assistant:'<img>'}), null);
assert(infrastBrief({plan_index:null, rooms:[], process:[], truncated:false, assistant:'unconfirmed'}).includes('更换助理未见确认'));
''')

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

    def test_room_actions_are_bounded_and_are_not_staffing_signals(self):
        self.check('''
data.rooms[1].confirms=0;
data.rooms[1].actions={transfer:1};
data.rooms.push({...room, facility:"Reception", actions:{send:1, exchange:1, recheck:1, quick_send:1, send_confirm:2}});
const projected=projectInfrast(data);
data.rooms[1].actions.transfer=5;
const html=renderInfrastReview(projected);
for (const name of ["赠送确认操作 2 次","二次确认 1 次","仍见开启按钮，需复核","线索已送达","快捷传递重复线索操作 1 次"])
  assert(html.includes(name),html);
assert.equal(projected.rooms[1].confirms,0);
for(const actions of [[],{},null,{transfer:1},{send:0},{send:true},{send:10000},{constructor:1}]) {
  data.rooms[2].actions=actions;
  assert.equal(projectInfrast(data),null);
}
''')

    def test_dispatch_plan_vs_distinct_rooms_not_visits_or_confirm_clicks(self):
        self.check('''
data.planned = {Mfg:['group', 'auto', 'skip'], Dorm:['roster','keep']};
Object.assign(room, {swipes:4, kept:'candidates_working'});
data.rooms[1].confirms = 0;
const p = projectInfrast(data);
data.planned.Mfg.length = 0;
const html = renderInfrastReview(p);
for (const term of ['计划换人 3 间，其中已进房 2 间、见确认信号 1 间', '计划：干员编组', '制造站 02（自动补位）',
                    '制造站 03（跳过）', '宿舍 02（未指定换人）', '干员列表滑动回执 4 次', '曾保持原样：候选均在岗']) {
  assert(html.includes(term), html);
}
assert(infrastBrief({...p,rooms:[],process:[]}).includes('计划换人 3 间，其中已进房 0 间、见确认信号 0 间'));
assert(!renderInfrastReview({...p,rooms:[]}).includes('耗时最长'));
for (const planned of [null, {}, [], {Dorm:[]}, {Mfg:['roster', '<img>']}, {Dorm:Array(10).fill('roster')},
                       {constructor:['keep']}, {AssistantChange:['group']}, {Mfg:['constructor']}]) {
  assert.equal(projectInfrast({...p,planned}), null);
}
assert.equal(projectInfrast({...p, plan_index:null}), null);
''')

    def test_assistant_signals_are_not_shift_receipts(self):
        self.check('''
const control = {...room, facility:'Control', assistant_visits:1, assistant_confirms:1};
const review = {...data, rooms:[control], planned:{Control:['group']}};
assert.deepEqual(projectInfrast(review), review);
assert(renderInfrastReview(review).includes('其中更换助理：进房 1 次 · 确认信号 1 次'));
assert(infrastBrief(review).includes('已进房 1 间、见确认信号 1 间'));
control.confirms = 1;
assert(infrastBrief(review).includes('已进房 1 间、见确认信号 0 间'));
control.visits = 1;
control.operators = 0;
assert(infrastBrief(review).includes('已进房 0 间、见确认信号 0 间'));
assert(renderInfrastReview(review).includes('排班中未见进房回执：控制中枢 01'));
for (const patch of [{facility:'Dorm'}, {index:1}, {assistant_visits:true}, {assistant_visits:2},
                     {assistant_confirms:2}, {assistant_confirms:-1}, {assistant_confirms:'private'}]) {
  assert.equal(projectInfrast({...review,rooms:[{...control,...patch}]}), null);
}
for (const field of ['assistant_visits','assistant_confirms']) {
  const partial = {...control};
  delete partial[field];
  assert.equal(projectInfrast({...review,rooms:[partial]}), null);
}
''')

    def test_reject_unknown_values_extra_fields_duplicates_and_malformed_types(self):
        self.check('''
const bad = [null, [], {}, {...data,raw:'private'}, {...data,plan_index:-1}, {...data,truncated:1},
  {...data,rooms:[room,room]}, {...data,process:[signal,signal]}, {...data,process:[{...signal,recovered:4}]},
  {...data,process:[{...signal,facility:'unknown'}]}, {...data,rooms:[],process:[]}];
for (const patch of [{facility:'constructor'},{facility:'<img>'},{index:false},{visits:0},{confirms:10000},
                     {kept:'constructor'},{kept:'<img>'},{swipes:'4'},{swipes:0},
                     {elapsed_ms:-1},{operators:1.5},{issues:['group','group']},{issues:['<script>']},{names:[]}]) {
  bad.push({...data,rooms:[{...room,...patch}]});
}
for (const v of bad) {
  assert.equal(projectInfrast(v), null);
  assert.equal(renderInfrastReview(v), '');
  assert.equal(infrastBrief(v), '');
}
''')
