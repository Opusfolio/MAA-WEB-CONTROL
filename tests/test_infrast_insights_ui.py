"""Offline history selection and native-shaped, synthetic room receipts only."""
import json
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from app.events import EventBus
from app.run_reports import RunReports
from test_run_history_ui import BOOT, FIXTURE


ROOMS = r"""
const room = {facility:'Mfg',index:0,visits:2,operators:1,confirms:2,issues:[],elapsed_ms:4000};
const dorm = {...room,facility:'Dorm',visits:1,confirms:0,elapsed_ms:500};
const base = {plan_index:4, planned:{Mfg:['group','skip'],Dorm:['roster','auto','keep']},
  rooms:[dorm,room],truncated:false,process:[]};
function row(n, patch={}, fields={}, extra={}) {
  const day=`2026-01-${String(n).padStart(2,'0')}`;
  const started_at=day+'T03:00:00Z',ended_at=day+'T03:01:00+00:00';
  return {...sample,day,started_at,ended_at,id:n.toString(16).padStart(32,'0'),steps:[{...step,kind:'Infrast',
    started_at,ended_at,infrast:{...base,...patch},...fields}],...extra};
}
function select(...rows) {
  snapshot.runs=rows;
  const before=JSON.stringify(snapshot);
  const samples=infrastSamples(filteredRuns(snapshot));
  assert.equal(JSON.stringify(snapshot),before);
  return samples;
}
"""


@unittest.skipUnless(shutil.which('node'), 'node is not available')
class InfrastInsightsTest(unittest.TestCase):
    def js(self, script):
        result = subprocess.run(['node', '-e', BOOT], cwd=Path(__file__).resolve().parents[1],
                                input=FIXTURE + ROOMS + script, capture_output=True, encoding='utf-8', timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_legacy_missing_confirmations_still_have_timing_but_are_not_success(self):
        self.js(r"""
const original=row(1);
const s=select(original);
assert.equal(s.items.length,1);
assert.equal(s.items[0].run.status,'partial');
assert.equal(s.items[0].step.status,'unconfirmed');
assert.equal(original.status,'completed');
assert.match(renderRunHistory(snapshot),/宿舍 1 未见换班确认/);
""")

    def test_bounded_closed_projection_and_ignored_steps(self):
        self.js(r"""
const malformed=[{truncated:true},{rooms:[room,room]}, {rooms:[{...room,names:['private']}]},
  {planned:{constructor:['roster']}},{process:[{facility:'<img>',errors:1,recovered:0}]}, {raw:'private'}];
const bad=[...malformed.map((patch,i)=>row(i+1,patch)),row(7,{}, {infrast:undefined}),
  row(8,{}, {reason:'unknown'}),row(9,{}, {status:'failed'}),row(10,{}, {started_at:null}),
  row(11,{}, {}, {omitted:1,status:'partial'}),row(12,{}, {}, {status:'review'}),
  row(13,{}, {}, {status:'running'}),row(14,{}, {}, {status:'interrupted',ended_at:null}),
  row(15,{}, {}, {status:'skipped'}),row(16,{}, {}, {status:'unconfirmed'})];
const s=select(...bad,row(17,{}, {}, {simulated:true}),row(18,{}, {}, {simulated:null}));
assert.equal(s.items.length,0);assert.equal(s.excluded,bad.length);
const html=renderInfrastInsights(filteredRuns(snapshot));
assert.match(html,/暂无可分析步骤/);assert.doesNotMatch(html,/secret|private|<img|progress|data-infrast-sample/);
assert.equal(renderInfrastInsights(filteredRuns({...snapshot,history_available:false})),'');
assert.equal(renderInfrastInsights([]),'');
assert.doesNotMatch(renderInfrastAnalysis(s,-1),/基建步骤|undefined/);
""")

    def test_timeline_bounds_sub_millisecond_order_and_room_subtotals(self):
        self.js(r"""
const t='2026-01-08T03:00:00', endT='2026-01-08T03:01:00';
const a=row(8), b={...a,id:'b'.repeat(32),ended_at:endT+'.000010Z',steps:[{...a.steps[0],ended_at:endT+'.000009Z'}]};
const c={...a,id:'c'.repeat(32),ended_at:endT+'.000010Z',steps:[{...a.steps[0],ended_at:endT+'.00001+00:00'}]};
const s=select(a,b,c,row(1,{}, {started_at:t+'Z'}),row(2,{}, {ended_at:endT+'Z'}),
  row(3,{}, {ended_at:'2026-01-03T03:00:00.001Z'}), row(4,{}, {ended_at:'2026-01-04T02:59:59Z'}),
  row(5,{}, {}, {started_at:'2026-01-05T03:00:00.000001Z'}),row(6,{}, {}, {ended_at:'2026-01-06T03:00:59.999999Z'}),
  row(7,{}, {}, {steps:[row(7).steps[0],row(7).steps[0]]}));
assert.deepEqual(s.items.map(i=>i.run.id),[c.id,b.id,a.id]);assert.equal(s.excluded,8);
assert.equal(infrastComparison(s.items,s.items[0]).history.count,0);
assert.equal(infrastSamples(filteredRuns({history_available:true,runs:[row(1,{}, {ended_at:'2026-01-01T03:00:04.500Z'})]})).items.length,1);
const overlap=row(1);overlap.steps.push({...overlap.steps[0],order:2});
assert.equal(select(overlap).items.length,0);
""")

    def test_recovered_login_counts_only_completed_retry_not_first_attempt(self):
        self.js(r"""
const retry=row(5);const first={...retry.steps[0],order:2,reason:'login_expired',status:'recovered',
  infrast:{...base,rooms:[]},ended_at:'2026-01-05T03:00:05Z'};
const wake={...step,kind:'StartUp',started_at:retry.started_at,ended_at:retry.started_at};
retry.steps=[wake,first,{...wake,attempt:2,started_at:first.ended_at,ended_at:first.ended_at},
  {...retry.steps[0],order:2,attempt:2,started_at:first.ended_at}];
const s=select(retry,row(4));
assert.equal(s.items.length,2);assert.equal(s.excluded,1);
assert.equal(s.items[0].step.attempt,2);assert.equal(s.items[0].ms,55000);
assert.equal(infrastComparison(s.items,s.items[0]).signals.confirmed.length,1);
assert.match(renderInfrastAnalysis(s,0),/第 2 步第 2 次/);
retry.steps.pop();assert.equal(select(retry).items.length,0);
""")

    def test_weighted_signals_but_one_duration_per_prior_run(self):
        self.js(r"""
const before=row(3,{rooms:[{...room,elapsed_ms:1000},dorm]});
before.steps.unshift({...before.steps[0],order:2,ended_at:'2026-01-03T03:00:15Z',infrast:{...base,rooms:[{...room,elapsed_ms:9000},dorm]}});
before.steps[1].started_at='2026-01-03T03:00:20Z';
const s=select(row(2,{rooms:[]}),row(6),before,row(4,{rooms:[{...dorm,elapsed_ms:null},{...room,elapsed_ms:2000}]},
  {ended_at:'2026-01-04T03:00:30Z'},{status:'failed'}),row(3),row(8));
const prior=JSON.stringify(s), out=infrastComparison(s.items,s.items[1]);
assert.equal(JSON.stringify(s),prior);assert.equal(s.items[1].run.day,'2026-01-06');
assert.deepEqual(out.history,{count:3,shifts:9,visited:4,confirmed:2});
assert.deepEqual(out.reference,{count:2,ms:35000});
assert.deepEqual(out.ranking.map(r=>r.reference),[{count:2,ms:1500},{count:1,ms:500}]);
const text=renderInfrastAnalysis(s,1);
for(const clue of ['此前 2 轮中位 35 秒 · 多 25 秒','此前 3 轮合计 4/9 间次','此前 3 轮合计 2/9 间次',
  '未见进房：宿舍 02','已进房、未见确认：宿舍 01','500 毫秒 · 持平','确认信号不代表换班成功']) assert.ok(text.includes(clue),clue);
assert.ok(text.indexOf('制造站 01') < text.indexOf('500 毫秒'));
assert.doesNotMatch(text,/private|secret|\.json|00000000|NaN|undefined|来源地址/);
assert.doesNotMatch(renderInfrastAnalysis(s,5),/轮中位|此前 \d/);
assert.match(renderInfrastAnalysis(s,5),/未见进房回执/);
""")

    def test_scope_plan_and_assistant_role_must_match(self):
        self.js(r"""
const control={...room,facility:'Control',assistant_visits:1,assistant_confirms:1,confirms:1};
const p={planned:{Control:['roster'],Dorm:['auto']},rooms:[control,dorm]};
const s=select(row(9,p),row(1,{...p,plan_index:3}),row(2,{...p,planned:{Control:['roster'],Dorm:['group']}}),
  row(3,{...p,rooms:[{...control,visits:1},dorm]}),row(4,{...p,rooms:[{...room,facility:'Control'},dorm]}),
  row(5,{...p,planned:{Dorm:['auto'],Control:['roster']},rooms:[dorm,{...control,confirms:2,elapsed_ms:6000}]}));
const out=infrastComparison(s.items,s.items[0]);
assert.equal(out.history.count,3);assert.equal(out.signals.visited.length,2);assert.equal(out.signals.confirmed.length,0);
assert.deepEqual(out.reference,{count:1,ms:60000});assert.match(renderInfrastAnalysis(s,0),/少 2 秒/);
assert.match(renderInfrastAnalysis(s,3),/未见进房：控制中枢 01/);
assert.match(renderInfrastAnalysis(s,0),/含助理 1 次/);
for(const id of [1,2]) {
  const raw=row(id); delete raw.steps[0].infrast.planned;
  snapshot.runs[id-1]=raw;
}
const two=select(...snapshot.runs.slice(0,2));
assert.equal(infrastComparison(two.items,two.items[0]).reference,null);
assert.match(renderInfrastAnalysis(two,0),/未留存派发时的房间安排/);
assert.doesNotMatch(renderInfrastAnalysis(two,0),/轮中位|间次|0\/0/);
""")

    def test_ranking_missing_times_and_kept_issue_are_not_treated_as_success(self):
        self.js(r"""
const s=select(row(4,{rooms:[{...dorm,elapsed_ms:null},{...room,kept:'candidates_low_mood',issues:['staff'],swipes:8}],
  process:[{facility:'unknown',errors:2,recovered:0}]}),row(3),row(2),row(1));
const html=renderInfrastAnalysis(s,0);
for(const clue of ['流程异常 2 次','曾保持原样：候选心情不符','需核对：可用干员不足','耗时未知','列表滑动 8 次','此前 3 轮中位 4 秒']) assert.ok(html.includes(clue));
assert.match(html,/制造站 01[\s\S]*宿舍 01<\/b> · 耗时未知/);
assert.doesNotMatch(html,/耗时未知[\s\S]*持平|确认成功|已换人|少 500 毫秒/);
const empty=renderInfrastAnalysis(select(row(5,{planned:{Dorm:['keep','skip']},rooms:[{...dorm,elapsed_ms:null}]})),0);
assert.match(empty,/没有计划换人的房间/);assert.doesNotMatch(empty,/progress|间次|0\/0/);
""")

    def test_all_pages_filters_navigation_and_export_stay_scoped(self):
        self.js(r"""
const s=select(...Array.from({length:13},(_,i)=>row(i+1)));
const original=JSON.stringify(exported());
const html=renderRunHistory(snapshot);assert.match(html,/13 步可查看/);assert.match(html,/此前 12 轮中位/);
assert.equal(s.items.length,13);assert.equal(runPage,1);
const stepNode={open:false,querySelector:()=>({focus:()=>stepNode.focus=true}),scrollIntoView:()=>stepNode.seen=true};
const runNode={open:false,querySelectorAll:()=>[stepNode]};
root.querySelector=sel=>{
  if(sel==='[data-infrast-sample]') return {selectedIndex:1};
  if(sel==='[data-run-results]') return results;
  assert.equal(sel,`[data-run-id="${row(12).id}"]`);return runNode;
};
click('locate-infrast');assert.equal(runPage,2);
assert.ok(runNode.open && stepNode.open && stepNode.focus && stepNode.seen);
assert.match(results.innerHTML,/<option value="1" selected>游戏日 2026-01-12/);
assert.equal(JSON.stringify(exported()),original);
change('from','2026-01-12');assert.equal(runPage,1);assert.match(results.innerHTML,/2 步可查看/);
change('source','manual');assert.doesNotMatch(results.innerHTML,/infrastInsights|轮中位/);
resetExecutionRecords();assert.equal(runFilter.from,'');assert.equal(scopedExecutionRecords(),null);
""")

    def test_archived_native_shaped_revisits_and_other_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'synthetic.json'
            now = datetime(2026, 1, 1, tzinfo=timezone.utc)
            events = EventBus()
            history = RunReports(path, events, now=lambda: now)
            call = SimpleNamespace(task_id='private-id', type='Infrast', params={'mode': 10000, 'plan_index': 4})
            planned = {k: ['roster'] * n for k, n in [('Mfg', 4), ('Trade', 3), ('Power', 3), ('Control', 1),
                                                       ('Reception', 1), ('Office', 1), ('Dorm', 4)]}

            def emit(code, **fields):
                payload = dict(taskid=1, taskchain='Infrast', account='private', **fields)
                events.publish(SimpleNamespace(type='maa.callback', detail=dict(message=code, details=payload)))

            for n, (identity, duration) in enumerate([('a', 20), ('b', 400), ('a', 24), ('a', 32)], 1):
                history.begin(str(n) * 32, identity * 64, now.date().isoformat(), [call], source='queue', simulated=False)
                history.appending(call)
                history.bound(1, call, planned_rooms=planned)
                history.dispatch()
                emit(10001)
                for facility, rooms in [*planned.items(), ('AssistantChange', ['assistant'])]:
                    sub = f'Infrast{facility}Task'
                    emit(20001, subtask=sub)
                    for index in range(len(rooms)):
                        details = dict(facility='Control' if facility == 'AssistantChange' else facility,
                                       index=index, names=['private-operator'])
                        emit(20003, what='EnterFacility', subtask=sub, details=details)
                        if facility != 'Control':
                            emit(20003, what='InfrastConfirmButton', subtask=sub, details=details)
                        now += timedelta(seconds=duration)
                    emit(20002, subtask=sub)
                emit(10002)
                history.finish('Completed', None)
                now += timedelta(minutes=1)
            self.assertNotIn(b'private', path.read_bytes())
            scoped = RunReports(path, EventBus()).snapshot('a' * 64)
            self.assertEqual(len(scoped['runs']), 3)
            self.js('const archived=' + json.dumps(scoped) + r""";
const s=infrastSamples(filteredRuns(archived));assert.equal(s.items.length,3);
const out=infrastComparison(s.items,s.items[0]);
assert.equal(out.ranking.length,17);assert.equal(out.signals.visited.length,17);assert.equal(out.signals.confirmed.length,16);
assert.equal(out.ranking[0].room.facility,'Control');assert.equal(out.ranking[0].room.elapsed_ms,64000);
assert.deepEqual(out.ranking[0].reference,{count:2,ms:44000});assert.deepEqual(out.reference,{count:2,ms:396000});
const html=renderInfrastInsights(filteredRuns(archived));
assert.match(html,/已进房、未见确认：控制中枢 01/);assert.match(html,/此前 2 轮中位 44 秒 · 多 20 秒/);
assert.doesNotMatch(html,/private|secret|11111111|22222222|33333333|44444444|400 秒/);
""")
