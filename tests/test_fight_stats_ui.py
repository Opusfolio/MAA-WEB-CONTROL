"""Exercise only the native scripts and synthetic execution snapshots."""

import csv
import io
import os
from pathlib import Path
import shutil
import subprocess
import unittest


BOOT = r"""
const fs = require('node:fs'), vm = require('node:vm');
const ctx = vm.createContext({assert:require('node:assert/strict'), window:{},
  document:{getElementById:()=>null}, emit:text=>process.stdout.write(text)});
for (const file of ['core/storage','core/state','views/tools/index','views/tools/fightRanking',
                    'views/tools/fightChart','views/tools/fightHeat','views/tools/fightBreakdown','views/tools/fightStats']) {
  vm.runInContext(fs.readFileSync('web/'+file+'.js','utf8'), ctx, {filename:file});
}
vm.runInContext(fs.readFileSync(0,'utf8'), ctx);
"""

FIXTURE = r"""
const row = {day:'2024-12-30', started_at:'2024-12-29T01:00:00Z', stage:'1-7',
  battles:3, rounds:1, sanity:18, sanity_known:true, medicine:1, expiring_medicine:0,
  stone:0, drops:{a:{name:'源岩',quantity:5}}, stats:[{quantity:999}], private:'never-export'};
const reports = [{...row,id:'a'}, {...row,id:'a'},
  {...row,id:'b',day:'2025-01-05',sanity_known:false,sanity:6,expiring_medicine:2},
  {...row,id:'c',day:'2025-01-06',stage:'CE-6',sanity_known:false,sanity:0,stone:1,
   drops:{b:{name:'源岩',quantity:7}}}];
const downloads = [], results = {}, root = {querySelector:()=>results};
function downloadTextFile(text, name) { downloads.push({text,name}); }
function change(fightFilter,value) {
  return onFightStatsChange({target:{dataset:{fightFilter},value,closest:()=>root}},reports);
}
function click(fightAction, source=reports) {
  const button = {dataset:{fightAction},closest:()=>root};
  return onFightStatsClick({target:{closest:()=>button}},source);
}
function snapshot() {
  click('json');
  return JSON.parse(downloads.pop().text);
}
"""


@unittest.skipUnless(shutil.which('node'), 'node is not available')
class FightStatsTest(unittest.TestCase):
    def check_js(self, script):
        result = subprocess.run(
            ['node', '-e', BOOT], cwd=Path(__file__).resolve().parents[1],
            input=FIXTURE + script, capture_output=True, encoding='utf-8',
            env={**os.environ, 'TZ': 'America/Los_Angeles'}, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_year_all_and_navigation_across_boundaries(self):
        self.check_js(r"""
const today='2025-01-06';
const shift=(day,period,step)=>fightWindow(day,period,step,today);
assert.deepEqual(shift('2024-03-31','month',-1),{from:'2024-02-01',to:'2024-02-29'});
assert.deepEqual(shift('2024-02-29','year',0),{from:'2024-01-01',to:'2024-12-31'});
assert.deepEqual(shift('2024-12-31','month',1),{from:'2025-01-01',to:today});
assert.deepEqual(shift('2025-01-06','week',-1),{from:'2024-12-30',to:'2025-01-05'});
assert.deepEqual(shift('2025-01-05','day',1),{from:today,to:today});
assert.equal(shift(today,'year',1),null);
assert.equal(shift('0001-01-01','day',-1),null);
assert.equal(shift('2025-02-29','week',0),null);
assert.equal(shift(today,'all',0),null);
assert.equal(fightNavigation(), '');
change('period','year');
assert.deepEqual(snapshot().periods.map(r=>[r.label,r.battles]),[['2025',6],['2024',3]]);
change('stage','1-7');
const move=action=>onFightStatsClick({target:{closest:()=>({dataset:{fightAction:action},closest:()=>root})}},reports,today);
move('previous'); assert.equal(snapshot().filter.from,'2024-01-01');assert.equal(snapshot().total.battles,3);
move('next');assert.equal(snapshot().filter.to,today);assert.equal(snapshot().filter.stage,'1-7');
move('next');assert.equal(snapshot().filter.from,'2025-01-01');
change('period','week');change('from','2025-01-02');move('align');
assert.equal(snapshot().filter.from,'2024-12-30');assert.equal(snapshot().filter.to,'2025-01-05');
move('current');assert.match(results.innerHTML,/筛选范围内没有/);
change('period','all');move('clearDates');
assert.equal(snapshot().periods.length,1);assert.equal(snapshot().total.battles,6);
assert.match(results.innerHTML,/期间汇总/);
assert.doesNotMatch(results.innerHTML,/按开始日定位/);
""")

    def test_server_calendar_dedup_and_known_subtotal(self):
        self.check_js(r"""
const before = JSON.stringify(reports);
assert.match(renderFightStats(reports), /作战日报/);
assert.equal(snapshot().periods.length,3);
change('period','week');
const data = snapshot();
assert.deepEqual(data.periods.map(r=>r.label),['2025-01-06','2024-12-30']);
assert.equal(data.periods[1].battles,6);
assert.equal(data.total.rounds,3);
assert.equal(data.total.sanity,24);
assert.deepEqual(data.total.unknown,['sanity']);
assert.equal(data.periods[0].sanity,null);
assert.match(results.innerHTML,/24（部分未知）/);
assert.equal(data.total.medicine,3);
assert.equal(data.total.expiring_medicine,2);
assert.equal(data.total.stone,1);
assert.deepEqual(data.materials.map(m=>[m.id,m.quantity]),[['a',10],['b',7]]);
assert.equal(data.stages.length,2);
change('period','month');
assert.deepEqual(snapshot().periods.map(r=>r.label),['2025-01','2024-12']);
assert.equal(JSON.stringify(reports),before);
""")

    def test_unbalanced_rounds_remain_visible_and_marked_in_filtered_exports(self):
        text = self.check_js(r"""
reports[2].uncertain_rounds = true;
const data = snapshot();
assert.equal(data.total.uncertain_rounds,true);
assert.equal(data.total.battles,9); assert.equal(data.total.medicine,3);
assert.deepEqual(data.periods.filter(r=>r.uncertain_rounds).map(r=>r.label),['2025-01-05']);
assert.deepEqual(data.stages.filter(r=>r.uncertain_rounds).map(r=>r.label),['1-7']);
assert.deepEqual(data.materials.filter(r=>r.uncertain_rounds).map(r=>[r.id,r.quantity]),[['a',10]]);
assert.match(renderFightStats(reports),/结算待核.*回执小计/);
click('csv'); emit(downloads.pop().text);
change('stage','CE-6');
assert.doesNotMatch(results.innerHTML,/结算待核/);
assert.equal(snapshot().total.uncertain_rounds,undefined);
""")
        rows = list(csv.reader(io.StringIO(text.lstrip('\ufeff'))))
        self.assertTrue(all(len(r) == len(rows[0]) for r in rows))
        self.assertEqual([r[0] for r in rows if r[-1] == '结算待核'], ['总计', '游戏日', '关卡', '材料'])

    def test_filtered_exports_and_reset(self):
        self.check_js(r"""
change('period','week'); change('from','2025-01-05'); change('to','2025-01-06');
change('stage','1-7');
assert.equal(snapshot().total.battles,3);
assert.equal(snapshot().materials[0].quantity,5);
for(const format of ['csv','json']) {
  click(format);
  const file = downloads.pop();
  assert.equal(file.name,'fight-stats-week.'+format);
  assert.doesNotMatch(file.text,/CE-6|never-export|999/);
}
change('to','2024-12-01');
assert.match(results.innerHTML,/开始日不能晚于结束日/);
click('csv'); click('json'); assert.equal(downloads.length,0);
click('reset'); assert.match(root.outerHTML,/作战日报/);
assert.equal(snapshot().total.battles,9);
change('stage','CE-6'); resetFightStats();
assert.equal(snapshot().filter.stage,'');
click('json',[]); assert.equal(downloads.length,0);
assert.equal(change('other','foo'),false);
assert.equal(onFightStatsClick({target:{closest:()=>null}},reports),false);
""")

    def test_material_sources_include_zero_drop_samples_and_separate_namesakes(self):
        text = self.check_js(r"""
reports.forEach(r=>r.drop_rounds=1);
reports.push({...row,drop_rounds:1,drops:{}}, {...row,stage:'@other',drop_rounds:1});
const before=JSON.stringify(reports);
change('item','a');
assert.match(results.innerHTML,/共 2 种/);
const focus=snapshot().focus;
assert.deepEqual(focus.sources.map(s=>[s.label,s.quantity,s.battles,s.cost]),
  [['1-7',10,9,null],['@other',5,3,3.6]]);
assert.equal(focus.sources[0].per100,1000/9);
assert.equal(JSON.stringify(reports),before);
click('csv');emit(downloads.pop().text);
change('stage','CE-6');
assert.equal(snapshot().focus,undefined);
change('stage','');assert.equal(snapshot().focus,undefined);
change('item','a');click('reset');assert.equal(snapshot().focus,undefined);
""")
        rows = list(csv.reader(io.StringIO(text.lstrip('\ufeff'))))
        self.assertTrue(all(len(r) == len(rows[0]) for r in rows))
        self.assertEqual(rows[-2][-2:], ['111.11', '未核实'])
        self.assertEqual(rows[-1][1], "'@other")
        self.assertEqual(rows[-1][-2:], ['166.67', '3.60'])

    def test_partial_sources_protect_legacy_receipts_and_unknown_costs(self):
        self.check_js(r"""
reports.splice(0,reports.length,{...row,stage:'<stage>',drops:{'<id>':{name:'<img>',quantity:2}}});
change('item','<id>');
assert.doesNotMatch(results.innerHTML,/<img>|<stage>|<id>/);
const source=()=>snapshot().focus.sources[0];
for(const patch of [{},{drop_rounds:0},{drop_rounds:1,uncertain_rounds:true},{drop_rounds:2}]) {
  Object.assign(reports[0],{uncertain_rounds:false},patch);
  assert.equal(source().per100,null); assert.equal(source().cost,null);
}
reports[0].drop_rounds=1;
assert.equal(source().cost,9);
reports[0].sanity_known=false;
assert.equal(source().per100,200/3); assert.equal(source().cost,null);
assert.doesNotMatch(renderFightStats([]),/材料来源|&lt;id/);
assert.equal(snapshot().focus,undefined);
""")

    def test_history_ranking_includes_zero_drops_but_never_exports_hidden_history(self):
        self.check_js(r"""
let client='Official';
const UI_OPTIONS={by_client:{Official:{report_material_ids:['a']}}};
function activeClientType() {return client;}
const sample=(stage,n,sanity=6,day='2024-12-29')=>({...row,stage,day,sanity,drop_rounds:1,
  drops:n ? {a:{name:'源岩',quantity:n}} : {}});
reports.splice(0,reports.length,sample('A',0,6,row.day),sample('B',8,1,row.day),
  sample('C',2,3,row.day),{...sample('D',3,8,row.day),sanity_known:false});
for(let i=0;i<5;i++)reports.push(sample('A',2),sample('C',2,3),sample('<outside>',2,1));
change('from',row.day);change('item','a');
const history=fightRankHistory(fightSessions(reports), new Set(['A','B','C','D']), 'a');
assert.deepEqual(history.rows.map(r=>[r.stage,r.reliable]),[['C',true],['B',false],['A',false]]);
assert.equal(history.rows[2].cost,3.6);
assert.equal(history.rows[2].battles,18);
assert.equal(history.rows[0].error,0);
assert.equal(history.rows[1].error,1.96/Math.sqrt(3));
assert.deepEqual(history.omitted,['D']);
assert.equal(history.outside.stage,'<outside>');
assert.match(results.innerHTML,/列表外的历史最优关卡：&lt;outside&gt;/);
assert.doesNotMatch(results.innerHTML,/<outside>|NaN|Infinity/);
for (const format of ['json','csv']) {
  click(format);assert.doesNotMatch(downloads.pop().text,/outside|历史最优/);
}
client='Other';
assert.doesNotMatch(renderFightStats(reports),/历史单件理智排名/);
client='Official';UI_OPTIONS.by_client.Official.report_material_ids=[];
assert.doesNotMatch(renderFightStats(reports),/历史单件理智排名/);
""")

    def test_rank_error_by_segment_and_incomplete_stage_exclusion(self):
        self.check_js(r"""
const samples=[0,2,2,2,4].map(quantity=>({quantity,battles:3}));
assert.ok(Math.abs(fightRankError(samples,10,15)-2.776*Math.sqrt(10)/10)<1e-12);
assert.equal(fightRankError([{quantity:100,battles:1}],100,1),1.96);
const data=[{...row,drop_rounds:1}];
const rank=()=>fightRankHistory(fightSessions(data),new Set(['1-7']),'a');
assert.equal(rank().rows.length,1);
for(const extra of [{},{drop_rounds:1,uncertain_rounds:true},{drop_rounds:1,sanity_known:false}]) {
  data[1]={...row,...extra};
  assert.equal(rank().rows.length,0);assert.deepEqual(rank().omitted,['1-7']);
}
""")

    def test_chart_uses_game_hour_and_marks_unsupported_timestamps(self):
        self.check_js(r"""
const day='2024-02-29';
const at=(started_at,offset)=>fightHour({day,started_at},offset);
assert.equal(at('2024-02-28T19:00:00.000123Z',9),0);
assert.equal(at('2024-03-01T03:59:00+09:00',9),23);
assert.equal(at('2024-02-29T11:00:00Z',-7),0);
for(const stamp of [null,0,'2024-03-01T04:00:00+09:00','2024-02-29T19:00','2024-02-29T24:00:00Z'])
  assert.equal(at(stamp,9),null);
assert.equal(at('2024-02-29T04:00:00+09:00'),null);
const sessions=fightSessions(['2024-02-28T19:00:00Z','2024-02-28T19:59:00Z','2024-03-01T03:30:00+09:00',null]
  .map(started_at=>({...row,started_at,day,expiring_medicine:1,stone:1})));
const stats=buildFightStats(sessions);
const {unit,buckets,skipped}=fightChartData(stats,sessions,day,9);
assert.equal(unit,'小时');assert.equal(buckets.length,24);assert.equal(skipped,1);
assert.equal(buckets[0].value,36);assert.equal(buckets[0].medicine,4);
assert.equal(buckets[23].value,18);assert.equal(buckets[23].label,'次日 03:00');
assert.equal(fightChartValue(buckets[1]),'无记录');
assert.doesNotMatch(fightChart(stats,sessions,day,9),/<line |NaN|Infinity/);
assert.match(fightChart(stats,sessions,day,9),/有 1 段时间无法核对/);
""")

    def test_adaptive_chart_covers_range_without_allocating_by_days(self):
        self.check_js(r"""
const group=(to,from='2024-01-01',period='all')=>fightChartBuckets(from,to,period);
assert.equal(group('2024-02-29','2024-02-01','month').buckets.length,29);
assert.equal(group('2026-06-30').buckets.length,30);
assert.equal(group('2026-07-01').unit,'季度');
assert.equal(group('2031-06-30').buckets.at(-1).label,'2031 Q2');
assert.equal(group('2031-07-01').unit,'等分时段');
const spans=group('9999-12-31','0001-01-01','day').buckets;
assert.equal(spans.length,30);assert.equal(spans[0].from,'0001-01-01');
assert.match(spans[29].label,/9999-12-31$/);
for(let i=1;i<spans.length;i++) assert.equal(fightDatePlus(spans[i-1].label.slice(-10),1),spans[i].from);
assert.deepEqual([0,1,2,3,5,6,10,11,21,51].map(fightAxisMax),[1,1,2,5,5,10,10,20,50,100]);
""")

    def test_trend_follows_filters_and_does_not_fill_unknown_or_future_values(self):
        self.check_js(r"""
change('period','week');change('to','2025-01-12');
const sessions=fightSessions(reports);
const chart=()=>fightChartData(buildFightStats(sessions),sessions,'2025-01-06',8);
assert.equal(chart().buckets.length,8);
assert.equal(fightChartValue(chart().buckets.at(-1)),'未知');
assert.equal(fightChartValue(chart().buckets[6]),'6（待核）');
assert.match(results.innerHTML,/fightLine stone/);
change('item','a');
assert.equal(fightChartValue(chart().buckets.at(-1)),'未知');
reports.at(-1).drop_rounds=1;
assert.equal(fightChartValue(chart().buckets.at(-1)),'0');
assert.doesNotMatch(results.innerHTML,/fightLine|NaN|undefined/);
change('stage','1-7');
assert.equal(fightChartValue(chart().buckets.at(-1)),'无记录');
""")

    def test_heatmap_quartiles_and_leap_year_exclude_unknown_and_future_days(self):
        self.check_js(r"""
const today='2024-03-01';
const samples=[0,1,2,3,4,10,1000,999].map((sanity,i)=>({...row,sanity,sanity_known:sanity!==1000,
  day:fightDatePlus('2024-02-24',i)}));
samples.push({...row,day:'2024-02-29',sanity:90});
const entries=fightSessions(samples);
const data=fightHeatData(entries,'2024',null,today);
assert.equal(data.count,366);assert.equal(data.lead,0);
assert.equal(fightHeatData(entries,'2023',null,today).lead,6);
assert.equal(fightHeatData(entries,'2025',null,today),null);
assert.deepEqual(data.cuts,[2,3,4]);
assert.deepEqual([...data.daily.values()].map(b=>b.level),[0,1,1,2,3,4,'unknown']);
assert.equal(data.daily.get('2024-02-29').value,100);
const html=fightHeatGrid(entries,'2024',null,today);
assert.match(html,/2024-02-29 · 理智 100/);assert.doesNotMatch(html,/2024-03-02/);
const item={id:'a',name:'<img>'};
assert.equal(fightHeatData(entries,'2024',item,today).daily.get('2024-02-29').level,'unknown');
assert.doesNotMatch(fightHeatGrid(entries,'2024',item,today),/<img>/);
""")

    def test_day_zoom_and_return_require_current_visible_data(self):
        self.check_js(r"""
const today='2025-01-06',resultsNode={};
const button={dataset:{},closest:()=>({querySelectorAll:()=>[],querySelector:key=>key==='[data-fight-results]' ? resultsNode : null})};
const zoom=(fightAction,reportDate,source=reports)=>{
  button.dataset={fightAction,reportDate};
  onFightStatsClick({target:{closest:()=>button}},source,today,8);
};
change('period','year');change('stage','1-7');change('item','a');change('heat','2025');
zoom('heatDay','2025-01-06');
zoom('heatDay','2025-01-05',[]);
zoom('heatDay','2024-12-30');
assert.equal(snapshot().filter.period,'year');
zoom('heatDay','2025-01-05');
assert.equal(snapshot().filter.period,'day');assert.equal(snapshot().total.battles,3);
assert.match(resultsNode.innerHTML,/返回年度热力图/);
zoom('heatBack');assert.equal(snapshot().filter.period,'year');
assert.equal(snapshot().total.battles,6);
assert.equal(snapshot().focus.id,'a');assert.equal(snapshot().filter.stage,'1-7');
assert.match(resultsNode.innerHTML,/年度作战热力图/);
zoom('heatDay','2025-01-05');resetFightStats();zoom('heatBack');
assert.equal(snapshot().filter.stage,'');assert.equal(snapshot().focus,undefined);
""")

    def test_paginated_segments_by_game_time_and_scoped_group_drops(self):
        self.check_js(r"""
reports.splice(0,reports.length,...Array.from({length:21},(_,i)=>({...row,id:'id-'+i,stage:'S'+i,
  status:'completed',stars:3,started_at:'2024-12-30T'+String(19-i).padStart(2,'0')+':00:00Z'})));
reports.at(-1).started_at='2024-12-29T20:30:00Z';
reports[0].started_at='2024-12-30T19:59:00Z';
let output={},target={querySelector:s=>s==='.fightBreakdown'?output:null};
const pageClick=fightAction=>onFightStatsClick({target:{closest:()=>({dataset:{fightAction},closest:()=>target})}},reports,'2024-12-30',8);
const html=renderFightStats(reports,'2024-12-30',8);
assert.match(html,/逐段结算（21）/);assert.match(html,/04:30 · <strong>S20/);
assert.match(html,/已完成 · 3 ★/);
pageClick('forwardPage');assert.match(output.outerHTML,/第 2 \/ 3 页/);
pageClick('forwardPage');assert.match(output.outerHTML,/次日 03:59 · <strong>S0/);
assert.equal(snapshot().materials[0].quantity,105);
reports.splice(1);pageClick('backPage');
assert.doesNotMatch(output.outerHTML,/上一页|S20|id-0/);
change('period','week');assert.equal(fightPage,0);
reports.push({...row,drops:{a:{name:'源岩',quantity:1},b:{name:'源岩',quantity:3}},stage:'S0'},
             {...row,stage:'S2',sanity:90});
const groups=fightBreakdownGroups(fightSessions(reports),'week',8);
assert.deepEqual(groups.map(g=>g.stage),['S2','S0']);
assert.deepEqual([...groups[1].items.values()].map(i=>i.quantity),[6,3]);
assert.equal(groups[1].metrics.battles,6);
""")

    def test_drop_shortcuts_escape_names_and_revalidate_current_items(self):
        self.check_js(r"""
const pick=(reportItem,source=reports)=>onFightStatsClick({target:{closest:()=>({
  dataset:{fightAction:'inspectDrop',reportItem},closest:()=>({querySelector:k=>k==='[data-fight-results]'?results:null})})}},source);
reports.push({...row,stage:'<b>',status:'<script>',drops:{'"><img>':{name:'<script>',quantity:2}}});
pick('"><img>');assert.doesNotMatch(results.innerHTML,/<b>|<img>|<script>/);
assert.equal(snapshot().focus.id,'"><img>');pick('"><img>');assert.equal(snapshot().focus,undefined);
change('stage','CE-6');pick('a');assert.equal(snapshot().focus,undefined);
pick('b');assert.equal(snapshot().focus.id,'b');
pick('b',[]);assert.match(results.innerHTML,/暂无作战结算/);assert.equal(snapshot().focus,undefined);
""")

    def test_fight_chain_time_uses_rounds_and_verified_boundaries(self):
        self.check_js(r"""
const timed={...row,status:'completed',battles:12,rounds:2,chain_started_at:'2024-12-29T19:58:10Z',
 started_at:'2024-12-29T20:00:00Z',chain_ended_at:'2024-12-29T20:03:10Z'};
assert.equal(fightAverageTime([timed]),' · 每轮 2:30');
const short={...timed,rounds:1,chain_started_at:'2024-12-29T19:59:50Z',chain_ended_at:'2024-12-29T20:00:05Z'};
assert.equal(fightAverageTime([timed,short,row]),' · 每轮 1:45（计时 2/3 段）');
assert.match(fightRangeText(timed,8),/2024-12-30 03:58:10 至 2024-12-30 04:03:10/);
assert.equal(fightRangeText(timed,-7),'');
for(const extra of [{chain_ended_at:null},{chain_ended_at:timed.chain_started_at},{chain_started_at:'2024-12-29T20:02:00Z'},
  {rounds:0},{rounds:20},{uncertain_rounds:true},{status:'running'},{started_at:'2024-12-29T20:00:00'}]) {
  assert.equal(fightAverageTime([{...timed,...extra}]),'');
}
reports.splice(0,reports.length,timed);
assert.match(renderFightStats(reports,'2024-12-30',8),/每轮 2:30/);
for(const format of ['csv','json']) {click(format);assert.doesNotMatch(downloads.pop().text,/chain_started|19:58|20:03/);}
""")

    def test_rank_shortcut_opens_and_marks_only_the_verified_source(self):
        self.check_js(r"""
const UI_OPTIONS={by_client:{Official:{report_material_ids:['a']}}};
function activeClientType() {return 'Official';}
reports.splice(0,reports.length,...['<A>','B','C'].map((stage,i)=>
 ({...row,stage,drop_rounds:1,sanity:i===2?0:(i+1)*6,battles:2})));
const html=renderFightStats(reports);
assert.match(html,/每场件数 2.50 · 每件理智 1.20/);
assert.match(html,/每场件数 2.50 · 每件理智 未核实/);
assert.doesNotMatch(html,/<A>/);
const rank=(reportStage,reportItem='a')=>onFightStatsClick({target:{closest:()=>({
  dataset:{fightAction:'showRank',reportItem,reportStage},closest:()=>({querySelector:k=>k==='[data-fight-results]'?results:null})})}},reports);
rank('B');
assert.equal(snapshot().focus.id,'a');
assert.match(results.innerHTML,/class="fightRank" open/);
assert.match(results.innerHTML,/B · 排名 2 \/ 2 .*样本不足/);
assert.match(results.innerHTML,/aria-current="true"><th scope="row">B（来源）/);
rank('<A>');
assert.match(results.innerHTML,/&lt;A&gt; · 排名 1 \/ 2/);
assert.doesNotMatch(results.innerHTML,/<A>|B（来源）/);
rank('C');
assert.doesNotMatch(results.innerHTML,/aria-current="true"|排名 0/);
assert.match(results.innerHTML,/未纳入排名：C/);
change('stage','B');rank('<A>');
assert.doesNotMatch(results.innerHTML,/&lt;A&gt;（来源）|class="fightRank" open/);
click('reset');rank('B','b');assert.equal(snapshot().focus,undefined);
UI_OPTIONS.by_client.Official.report_material_ids=[];rank('B');assert.equal(snapshot().focus,undefined);
""")

    def test_chart_preference_stores_only_a_boolean_and_rank_jump_is_temporary(self):
        self.check_js(r"""
const seen=[];
globalThis.localStorage={getItem:()=>null,setItem:(key,value)=>seen.push([key,value])};
const UI_OPTIONS={by_client:{Official:{report_material_ids:['a']}}};
function activeClientType() {return 'Official';}
const before=snapshot();
click('toggleCharts');
assert.doesNotMatch(results.innerHTML,/作战趋势图/);
assert.match(results.innerHTML,/逐段结算/);
assert.deepEqual(snapshot(),before);
assert.deepEqual(seen,[['maa-web.fightChartCollapsed','true']]);
resetFightStats();assert.doesNotMatch(renderFightStats(reports),/作战趋势图/);
const target={querySelector:k=>k==='[data-fight-results]'?results:null};
onFightStatsClick({target:{closest:()=>({dataset:{fightAction:'showRank',reportItem:'a',reportStage:'1-7'},closest:()=>target})}},reports);
assert.match(results.innerHTML,/临时展开/);assert.match(results.innerHTML,/class="fightRank" open/);
assert.equal(seen.length,1);
click('reset');assert.doesNotMatch(root.outerHTML,/作战趋势图|临时展开/);
click('toggleCharts');assert.equal(seen.at(-1)[1],'false');
assert.match(results.innerHTML,/作战趋势图/);
globalThis.localStorage={setItem:()=>{throw Error('unavailable')}};
click('toggleCharts');assert.doesNotMatch(results.innerHTML,/作战趋势图/);
""")

    def test_material_grid_is_sorted_by_client_resource_and_only_uses_visible_sources(self):
        self.check_js(r"""
const UI_OPTIONS={by_client:{Official:{report_item_order:['b','a']}}};
function activeClientType() {return 'Official';}
reports.push({...row,stage:'<img>',drops:{a:{name:'<script>',quantity:12}},uncertain_rounds:true});
const before=snapshot();
click('groupItems');
const grid=()=>results.innerHTML.split('class="fightMaterialList">')[1].split('</section>')[0];
assert.ok(grid().indexOf('data-report-item="b"')<grid().indexOf('data-report-item="a"'));
assert.match(grid(),/&lt;img&gt; × 12\n1-7 × 10/);
assert.doesNotMatch(grid(),/<img>|<script>/);
assert.match(grid(),/结算待核/);
assert.deepEqual(snapshot(),before);
change('stage','1-7');assert.doesNotMatch(grid(),/img|CE-6|结算待核/);
change('item','a');assert.match(grid(),/aria-pressed="true"/);
click('groupStages');assert.equal(snapshot().focus,undefined);
assert.match(results.innerHTML,/逐段结算/);
click('groupItems');resetFightStats();assert.doesNotMatch(renderFightStats(reports),/fightMaterialList/);
""")

    def test_empty_bad_rows_and_consumable_only(self):
        self.check_js(r"""
for(const rows of [null,{},[null,{}, {...row,day:'2025-02-29'}, {...row,battles:-1}, {...row,rounds:'3'}]]) {
  assert.match(renderFightStats(rows),/暂无作战结算记录/);
}
reports.splice(0,reports.length,{...row,battles:0,rounds:0,day:'2024-02-29',sanity:0,
  stage:'未结算',medicine:2,stone:null,drops:null});
const data = snapshot();
assert.equal(data.total.medicine,2);
assert.equal(data.total.battles,0);
assert.equal(data.total.stone,null);
assert.deepEqual(data.total.unknown,['stone']);
assert.equal(data.materials.length,0);
reports.push({...row,sanity_known:false,sanity:0,drops:{a:null,b:{quantity:-1},c:{quantity:'4'}}});
assert.equal(snapshot().materials.length,0);
assert.doesNotMatch(renderFightStats(reports),/NaN|undefined|0（部分未知）/);
""")

    def test_spreadsheet_and_html_injection(self):
        text = self.check_js(r"""
reports.splice(0,reports.length,{...row, stage:' \t=HYPERLINK("<img>")',
 drops:{'@id':{name:'+x,"a"\n<script>',quantity:2},'\n-1':{name:'\u200b＝1',quantity:1}}});
assert.doesNotMatch(renderFightStats(reports),/<img>|<script>/);
click('csv'); emit(downloads.pop().text);
""")
        rows = list(csv.reader(io.StringIO(text.lstrip('\ufeff'))))
        self.assertTrue(all(len(r) == len(rows[0]) for r in rows))
        self.assertEqual(rows[3][1], "' \t=HYPERLINK(\"<img>\")")
        self.assertEqual(rows[4][-3:-1], ["'@id", "'+x,\"a\"\n<script>"])
        self.assertEqual(rows[5][-3:-1], ["'\n-1", "'\u200b＝1"])
