"""Read-only, manual-input sanity scenarios; no game, account or live clock needed."""
import shutil
import subprocess
import unittest
from pathlib import Path


RUNNER = r"""
const fs=require('node:fs'), vm=require('node:vm');
const context=vm.createContext({assert:require('node:assert/strict')});
for(const file of ['views/tools/sanityBudget','views/tools/sanityPlanner','views/basement/profiles','core/access']) {
  vm.runInContext(fs.readFileSync('web/'+file+'.js','utf8'),context,{filename:file});
}
vm.runInContext(fs.readFileSync(0,'utf8'),context,{filename:'scenario.vm.js'});
"""
SETUP = r"""
const slot=(minutes,cost,goal,series=1)=>({minutes:String(minutes),cost:String(cost),goal:String(goal),series:String(series)});
const fields=(balance,capacity,slots=[],tick='',reserve=0)=>({balance:String(balance),capacity:String(capacity),slots,tick:String(tick),reserve:String(reserve)});
const calc=(...args)=>sanityForecast(fields(...args));
const display=result=>sanityResult(result,Date.parse('2026-12-31T23:59:30Z'));
"""


@unittest.skipUnless(shutil.which('node'), 'node is not available')
class SanityPlannerTest(unittest.TestCase):
    def js(self, script):
        res = subprocess.run(['node', '-e', RUNNER], cwd=Path(__file__).resolve().parents[1],
                             input=SETUP+script, capture_output=True, encoding='utf-8', timeout=15)
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_unknown_phase_zero_and_optional_precise_tick(self):
        self.js(r"""
const zero=calc(0,150);assert.equal(zero.uncertain,true);assert.deepEqual(zero.firstFull,[53641,54000]);
assert.deepEqual(zero.remaining,[0,0]);assert.equal(zero.total,0);assert.equal(zero.rows.length,0);
assert.match(display(zero),/手填快照 · 0 \/ 150/);assert.match(display(zero),/不会实时更新/);
assert.deepEqual(calc(149,150).firstFull,[1,360]);
const known=calc(149,150,[slot(1,6,1)],60);
assert.equal(known.uncertain,false);assert.deepEqual(known.firstFull,[60,60]);
assert.deepEqual(known.rows[0].before,[150,150]);assert.deepEqual(known.idle,[0,0]);
assert.deepEqual(known.rows[0].fullAt,[2220,2220]);
assert.deepEqual(calc(149,150,[slot(1,6,1)],61).remaining,[143,143]);
assert.deepEqual(calc(0,1,[slot(6,1,1)]).remaining,[0,0]);
assert.equal(sanityDuration(0),'0 秒');assert.equal(sanityDuration(90061),'1 天 1 小时 1 分 1 秒');
""")

    def test_overfill_is_preserved_until_a_real_budget_drops_below_the_cap(self):
        self.js(r"""
const over=calc(153,150,[slot(10,3,1),slot(20,6,1),slot(25,6,1),slot(26,6,1)]);
assert.equal(over.uncertain,false);assert.deepEqual(over.firstFull,[0,0]);
assert.deepEqual(over.rows.map(r=>r.before[0]),[153,150,144,139]);
assert.deepEqual(over.rows.map(r=>r.paused[0]),[600,600,0,0]);assert.deepEqual(over.idle,[1200,1200]);
assert.deepEqual(over.rows.map(r=>r.headroom),[5,2,0,0]);assert.deepEqual(over.gained,[1,1]);
assert.deepEqual(over.rows[1].fullAt,[3360,3360]);assert.match(display(over),/至少消耗 4 点/);
const full=calc(150,150,[slot(10080,500,5)]);
assert.deepEqual(full.idle,[604800,604800]);assert.deepEqual(full.remaining,[150,150]);
assert.equal(full.rows[0].headroom,null);assert.match(display(full),/可缩短间隔/);
assert.equal(full.rows[0].readyAt,null);assert.match(display(full),/只等待恢复不够/);
""")

    def test_minimum_across_paths_and_full_reset_without_phantom_points(self):
        self.js(r"""
const result=calc(14,15,[slot(5,6,3,2),slot(11,6,3,2)],'',2);
assert.deepEqual(result.rows[0].before,[14,15]);assert.deepEqual(result.rows[0].after,[2,3]);
assert.deepEqual(result.rows[0].paused,[0,299]);assert.deepEqual(result.remaining,[3,4]);
assert.equal(result.rows[0].headroom,1);assert.deepEqual(result.gained,[1,2]);
assert.equal(result.spent,12);assert.equal(result.total,2);assert.equal(result.rows[1].need,11);
// Branches full at t=300 restart then. Others keep the original tick,
// so their last possible 12th point is at 360+11*360, not 660+11*360.
assert.equal(result.rows[1].remainder,1);assert.deepEqual(result.rows[1].readyAt,[4260,4320]);
const enough=calc(5,10,[slot(1,6,1),slot(6,6,1)]);
assert.equal(enough.rows[0].count,0);assert.deepEqual(enough.rows[0].readyAt,[60,360]);
assert.equal(enough.rows[1].count,1);assert.deepEqual(enough.remaining,[0,0]);
const crossing=calc(9,10,[slot(1,3,1),slot(2,1,1)]);
assert.deepEqual(crossing.rows[1].before,[6,7]);assert.deepEqual(crossing.rows[1].after,[5,6]);
assert.deepEqual(crossing.rows[1].fullAt,[1500,1800]);
""")

    def test_same_minute_costs_reserve_and_full_rounds(self):
        self.js(r"""
const data=fields(30,100,[slot(0,6,5,2),slot(0,2,4),slot(0,1,5,6),slot(18,2,10,2)],360,4);
const original=JSON.stringify(data), plan=sanityForecast(data);assert.equal(JSON.stringify(data),original);
assert.deepEqual(plan.rows.map(r=>r.count),[4,1,0,0]);assert.equal(plan.spent,26);assert.equal(plan.total,5);
assert.deepEqual(plan.remaining,[7,7]);assert.equal(plan.rows[2].remainder,5);assert.equal(plan.rows[2].need,0);
assert.equal(plan.rows[3].need,1);assert.deepEqual(plan.rows[3].readyAt,[1440,1440]);
const low=calc(1,10,[slot(0,1,5),slot(6,1,5)],'',3);
assert.equal(low.total,0);assert.deepEqual(low.remaining,[2,2]);assert.match(display(low),/低于保留量/);
assert.ok(!display(low).includes('NaN'));
""")

    def test_invalid_or_missing_input_never_means_zero_and_does_not_echo_text(self):
        self.js(r"""
const valid=fields(2,100,[slot(60,1,2)]);
for(const key of ['balance','reserve','capacity','tick']) for(const bad of [undefined,null,0,false,'-1','3.5','3e2',' 7','0x11','10000','<img src=x>']) {
  assert.throws(()=>sanityForecast({...valid,[key]:bad}),e=>!e.message.includes('<img'));
}
for(const key of ['capacity','balance','reserve'])assert.throws(()=>sanityForecast({...valid,[key]:''}));
for(const key of ['minutes','cost','series','goal']) for(const bad of ['',0,undefined,'1e2','-10','\n','+1','?']){
  assert.throws(()=>sanityForecast({...valid,slots:[{...valid.slots[0],[key]:bad}]}),/第 1 段/);
}
for(const args of [[0,0],[1,1,[],1],[2,1,[],360],[0,1,[],0],[0,1,[],361],[1,2,[slot(10081,3,3)]],
  [1,2,[slot(8,0,1)]],[1,2,[slot(1,1,0)]],[1,2,[slot(1,1,1,0)]],[1,2,[slot(1,1,1,11)]],
  [1,2,[slot(9,1,1),slot(8,1,1)]],[1,2,Array(13).fill(slot(1,1,1))]])assert.throws(()=>calc(...args));
assert.equal(calc(9999,9999,Array(12).fill(slot(10080,9999,9999,10))).rows.length,12);
assert.equal(calc(0,1,[slot('00001',1,1)],'060').total,1);
""")

    def test_extra_room_before_wait_is_hypothetical_and_respects_reserve(self):
        self.js(r"""
const one=(balance,cap,delay,tick,reserve=0)=>calc(balance,cap,[slot(delay,50,1)],tick,reserve).rows[0];
assert.equal(one(9,10,6,360).headroom,0); // Full exactly at the next instant.
assert.equal(one(9,10,6,359).headroom,1);
assert.equal(one(9,10,12,359).headroom,2);
assert.equal(one(9,10,12,359,8).headroom,null);
assert.equal(one(9,10,12,359,7).headroom,2);
assert.equal(one(12,10,0,'').headroom,0);
assert.equal(one(12,10,6,'').headroom,3);
assert.equal(one(12,10,7,'').headroom,4);
const full=calc(12,10,[slot(6,5,2)]);assert.deepEqual(full.remaining,[2,2]);
assert.match(display(full),/额外消耗 3 点/);assert.equal(full.spent,10);
""")

    def test_all_phases_against_independent_second_by_second_simulation(self):
        self.js(r"""
// Independent reference model ticks one second at a time, then admits a
// whole round only if every simulated balance can pay for it and the reserve.
let seed=1783;
const pick=n=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed%n};
const range=xs=>[Math.min(...xs),Math.max(...xs)];
for(let test=0;test<48;test++) {
  const cap=1+pick(15), balance=pick(cap), reserve=pick(5), slots=[];
  let minutes=0;
  for(let i=0;i<6;i++) {minutes+=pick(9);slots.push(slot(minutes,1+pick(4),1+pick(6),1+pick(3)));}
  const actual=calc(balance,cap,slots,'',reserve);
  const states=Array.from({length:360},(_,i)=>({left:i+1,n:balance,idle:0}));
  let time=0, spent=0;
  for(const [i,s] of slots.entries()) {
    const at=Number(s.minutes)*60;
    // Try all affordable extra spends, from zero upwards, for the whole wait.
    let headroom=null;
    const free=Math.max(0,Math.min(...states.map(p=>p.n))-reserve);
    for(let extra=0;extra<=free;extra++) {
      if(states.every(p=>{
        let n=p.n-extra, seconds=at-time, tick=p.left;
        while(seconds>0){if(n>=cap)return false;n++;seconds-=tick;tick=360;}
        return true;
      })) {headroom=extra;break;}
    }
    for(const p of states) {
      p.pause=0;
      p.old=p.n;
      for(let second=time;second<at;second++) {
        if(p.n===cap){p.idle++;p.pause++;continue;}
        if(!--p.left){p.n++;p.left=360;}
      }
    }
    time=at;
    const r=actual.rows[i];assert.deepEqual(r.before,range(states.map(p=>p.n)));
    assert.equal(r.headroom,headroom);assert.deepEqual(r.gained,range(states.map(p=>p.n-p.old)));
    assert.deepEqual(r.paused,range(states.map(p=>p.pause)));
    let count=0;
    while(count+Number(s.series)<=Number(s.goal) && states.every(p=>p.n-reserve>=s.cost*s.series)) {
      for(const p of states)p.n-=s.cost*s.series;
      count+=Number(s.series);spent+=s.cost*s.series;
    }
    assert.equal(r.count,count);assert.deepEqual(r.after,range(states.map(p=>p.n)));
    const reaches=target=>range(states.map(p=>p.n>=target?at:at+p.left+360*(target-p.n-1)));
    assert.deepEqual(r.fullAt,reaches(cap));
    const target=reserve+s.series*s.cost, wanted=count+Number(s.series)<=Number(s.goal);
    assert.equal(r.need,wanted?target-Math.min(...states.map(p=>p.n)):0);
    assert.deepEqual(r.readyAt,wanted && target<=cap?reaches(target):null);
  }
  assert.equal(actual.spent,spent);assert.deepEqual(actual.idle,range(states.map(p=>p.idle)));
  assert.deepEqual(actual.gained,range(states.map(p=>p.n-balance+spent)));
}
""")

    def test_profile_conflict_edit_and_login_erase_the_private_form(self):
        self.js(r"""
const dom=new Map(), opener={isConnected:true,focus(){}};
function $(id){
  if(!dom.has(id))dom.set(id,{open:false,focus(){},showModal(){this.open=true},close(){this.open=false},
    querySelector(){return this},replaceChildren(){this.innerHTML=''}});
  return dom.get(id);
}
profileSession={name:'fixture'};
const d=$('sanityDialog');
for(const action of [showProfileConflict,bumpProfileEditVersion,promptForAccess]) {
  openSanityPlanner(opener);assert.ok(d.open);assert.match(d.innerHTML,/当前理智/);
  d.innerHTML='private';action();assert.equal(d.open,false);assert.equal(d.innerHTML,'');
  assert.equal(d.onclick,null);assert.equal(d.oninput,null);assert.equal(sanityOpener,null);
}
openSanityPlanner({isConnected:false});assert.equal(d.open,false);
""")

    def test_display_keeps_dates_offsets_and_elapsed_time_separate(self):
        self.js(r"""
const RealDate=Date;
// Synthetic fixed +08 clock to avoid depending on the browser or host timezone.
class TestDate extends RealDate {
  constructor(ms){super(ms+8*3600000)} getTimezoneOffset(){return -480}
  getFullYear(){return this.getUTCFullYear()} getMonth(){return this.getUTCMonth()} getDate(){return this.getUTCDate()}
  getHours(){return this.getUTCHours()} getMinutes(){return this.getUTCMinutes()} getSeconds(){return this.getUTCSeconds()}
}
globalThis.Date=TestDate;
const stamp=RealDate.parse('2026-12-31T15:59:30Z');
const html=sanityResult(calc(9,10,[slot(1,3,1)],60),stamp);
assert.match(html,/2026-12-31 23:59:30 UTC\+08:00/);assert.match(html,/2027-01-01 00:00:30 UTC\+08:00/);
assert.match(html,/2027-01-01 00:18:30 UTC\+08:00/);
globalThis.Date=class extends TestDate {getTimezoneOffset(){return 210}};
assert.match(sanityInstant(stamp),/UTC-03:30/);
""")
