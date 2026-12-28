"""Exercise projected, synthetic history only; no browser or service."""

from pathlib import Path
import shutil
import subprocess
import unittest


BOOT = r"""
const fs = require('node:fs'), vm = require('node:vm');
const ctx = vm.createContext({assert:require('node:assert/strict'), TASK_NAMES:{StartUp:'开始唤醒',Infrast:'基建换班',Fight:'作战'}});
for (const file of ['fightStats', 'runRecovery', 'runHistory', 'runTrends']) {
  vm.runInContext(fs.readFileSync(`web/views/tools/${file}.js`, 'utf8'), ctx, {filename:file});
}
vm.runInContext(fs.readFileSync(0,'utf8'), ctx);
"""

FIXTURE = r"""
const start = '2024-03-02T00:00:00.250000+00:00', day = '2024-03-01';
const step = {kind:'Infrast', order:1, attempt:1, status:'completed', started_at:start,
  ended_at:'2024-03-02T00:00:04.25Z'};
const run = {day, simulated:false, status:'completed', steps:[step], started_at:start,
  ended_at:'2024-03-02T00:00:10.25Z'};
function render(...rows) {
  const runs = rows.map((row,i)=>({...run, id:i.toString(16).padStart(32,'0'), ...row}));
  const selected = filteredRuns({history_available:true, runs});
  const before = JSON.stringify(selected);
  const html = renderRunTrends(selected);
  assert.equal(JSON.stringify(selected), before);
  return html;
}
function cells(html,key) {
  const row = html.split(key === 'sum' ? '<tfoot>' : `datetime="${key}"`)[1].split('</tr>')[0];
  return Array.from(row.matchAll(/<td>(.*?)<\/td>/g), m=>m[1].replace('<small>',':').replace(/<[^>]+>/g,''));
}
"""


@unittest.skipUnless(shutil.which('node'), 'node is not available')
class RunTrendsUiTest(unittest.TestCase):
    def check_js(self, script):
        result = subprocess.run(
            ['node', '-e', BOOT], cwd=Path(__file__).resolve().parents[1],
            input=FIXTURE + script, capture_output=True, encoding='utf-8', timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_game_day_window_leap_gap_and_selection(self):
        self.check_js(r"""
const html = render({day:'2024-02-23'}, {day:'2024-03-03',simulated:true}, {},
  {day:'2024-03-04',simulated:null}, {day:'2024-02-24',status:'failed'});
assert.deepEqual(Array.from(html.matchAll(/datetime="(.*?)"/g),m=>m[1]),
  ['2024-02-24','2024-02-25','2024-02-26','2024-02-27','2024-02-28','2024-02-29',day]);
assert.deepEqual(cells(html,'2024-02-29'),['—','—','—','—']);
assert.deepEqual(cells(html,'2024-02-24'),['0%:0/1','1','10:1 轮','4:1 步']);
assert.deepEqual(cells(html,day),['100%:1/1','0','10:1 轮','4:1 步']);
assert.deepEqual(cells(html,'sum'),['50%:1/2','1','10:2 轮','4:2 步']);
runFilter.status = 'running';
const filtered = render({}, {day:'2024-01-01',status:'running'});
assert.match(filtered,/2023-12-26/);
assert.deepEqual(cells(filtered,'sum'),['—','—','—','—']);
""")

    def test_terminal_denominator_deduplication_and_projection(self):
        self.check_js(r"""
const id = 'a'.repeat(32);
const html = render({id}, {id}, {omitted:1}, {reason:'timeout'}, {simulated:true},
  ...['failed','partial','interrupted','stopped','review','skipped','running','unconfirmed','<img>'].map(status=>({status})));
assert.deepEqual(cells(html,'sum'),['20%:1/5','4','10:5 轮','4:5 步']);
assert.doesNotMatch(html,/<img>|aaaaaaaa/);
assert.match(html,/仅统计当前筛选下保留的历史/);
assert.equal(render(), '');
assert.doesNotMatch(render({simulated:true}, {simulated:null}, {day:'<img>'}),/<table|<img>|%/);
""")

    def test_expiry_is_counted_per_run_not_per_attempt_or_success_denominator(self):
        self.check_js(r"""
const wake = {...step,kind:'StartUp'}, base = {...step,order:2}, interrupted = {...base,status:'unconfirmed',reason:'login_expired'};
const login = {...wake,attempt:2}, retry = {...base,attempt:2};
const schedule = {slot:5,time:'18:05',mode:'snapshot',once:false,force:false};
const scheduled = {source:'scheduled',schedule,steps:[wake,interrupted]};
const done = {...scheduled,id:'f'.repeat(32),steps:[wake,{...interrupted,status:'recovered'},login,retry]};
const again = {...scheduled,status:'failed',steps:[wake,interrupted,login,{...interrupted,attempt:2}]};
const rows=[done,done,again,{...scheduled,status:'review'}, {...scheduled,status:'running'},
  {...scheduled,day:'2024-02-23',status:'failed'},{...scheduled,simulated:true},{...scheduled,source:'single',status:'stopped'},{}];
const html = render(...rows);
assert.match(html,/定时登录失效 4 轮 · 受阻项已恢复 1 · 等待确认 1 · 需核对 2/);
assert.deepEqual(cells(html,'sum').slice(0,2),['50%:2/4','2']);
runFilter.login='recovered'; const selected = render(...rows);
assert.match(selected,/定时登录失效 1 轮 · 受阻项已恢复 1/);
assert.deepEqual(cells(selected,'sum'),['100%:1/1','0','10:1 轮','4:1 步']);
runFilter.login='';assert.doesNotMatch(render({}, {source:'scheduled',schedule,steps:[wake,login]}),/定时登录失效/);
""")

    def test_weighted_means_and_slowest_completed_base_step(self):
        self.check_js(r"""
const prev = '2024-02-29';
const html = render({day:prev, ended_at:'2024-03-02T00:00:40.25Z', steps:[
  {...step,ended_at:'2024-03-02T00:00:16.25Z'}, {...step,kind:'Fight',order:2}]}, {},
  {status:'partial',steps:[{...step,status:'failed',ended_at:'2024-03-02T00:01:00Z'}, {...step,attempt:2}]});
assert.deepEqual(cells(html,'sum'),['66.7%:2/3','1','20:3 轮','8:3 步']);
assert.match(html,/基建单步最长 16 秒 · 2024-02-29/);
""")

    def test_missing_reverse_zero_and_fractional_intervals(self):
        self.check_js(r"""
const bad = [null,'<img>','2024-03-02T00:00:00.249999999Z','2024-03-01T23:59:59Z'];
const rows = bad.map(ended_at=>({status:'failed', ended_at, steps:[{...step,ended_at}]}));
assert.deepEqual(cells(render(...rows),'sum'),['0%:0/4','4','—','—']);
const html = render(...rows, {ended_at:start,steps:[{...step,ended_at:'2024-03-02T00:00:00.250001Z'}]});
assert.deepEqual(cells(html,'sum'),['20%:1/5','4','0:1 轮','&lt;0.1:1 步']);
assert.doesNotMatch(html,/<img>|NaN|Infinity/);
""")
