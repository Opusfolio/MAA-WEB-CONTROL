"""Exercise the classic scripts with the Python calendar's actual wire format."""
import json
import shutil
import subprocess
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.schedule_forecast import forecast


ROOT = Path(__file__).resolve().parents[1]


def fixture():
    def slot(**changes):
        row = dict(enabled=True, time="3:59", weekdays=[0], once=False, once_at=None, snapshot_id=None,
                   profile_name="daily", force_start=False, start_emulator=True)
        return SimpleNamespace(**{**row, **changes})

    cfg = SimpleNamespace(revision=4, enabled=True, emulator_launch=SimpleNamespace(
        enabled=True, command="docker start private-container", wait_seconds=60), slots=[
            slot(once=True, once_at="2026-01-05 03:59", profile_name='<img src="x">'),
            slot(weekdays=[0, 1], start_emulator=False, force_start=True, snapshot_id="b" * 32),
            slot(time="4", weekdays=[2]), slot(time="0", weekdays=[5]), slot(once=True),
            slot(once=True, once_at="2025-12-29 03:59"), slot(once=True, once_at="2026-01-12 03:59"),
            slot(weekdays=[]), slot(time="25:03"), slot(enabled=False, profile_name="hidden-source")])
    with patch("app.schedule_forecast._host_offset", side_effect=["+08:00", "+09:00", "+09:00", None]):
        week = forecast(cfg, datetime(2026, 1, 5, 3), {"2026-01-07 04:00": set()}, blocked=True)
    week["offset"] = "+08:00"
    return {"config": cfg, "week": week}


HARNESS = r"""
const fs=require('node:fs'), vm=require('node:vm'), assert=require('node:assert/strict');
const els={}, stored=[], focused=[], alarms=new Set();
for (const [,id] of fs.readFileSync('web/index.html','utf8').matchAll(/id="(timerForecast\w+)"/g)) {
  els[id]={listeners:{},hidden:false,scrollTop:0,innerHTML:'',textContent:'',
    addEventListener(type,fn){this.listeners[type]=fn},setAttribute(k,v){this[k]=v},
    click(e){return this.listeners.click(e)},focus(){focused.push(id)},replaceChildren(){this.innerHTML=''},
    querySelector(selector){return {focus:()=>focused.push(selector)}},
    showModal(){this.open=true},close(){this.open=false;this.listeners.close()}};
}
const {data,test}=JSON.parse(fs.readFileSync(0,'utf8'));
const ctx=vm.createContext({assert,window:{},stored,focused,alarms,AbortController,
  setTimeout(fn,ms){assert.equal(ms,60000);alarms.add(fn);return fn},clearTimeout(fn){alarms.delete(fn)},
  document:{getElementById:id=>els[id],querySelector:s=>s==='.afterRun'?null:{focus:()=>focused.push(s)}},
  localStorage:{getItem:()=>null,setItem:(k,v)=>stored.push(v)},
  renderSettingsView(){},isRunnerBusy:()=>false,showToast(){},addLocalLog(){}});
for(const path of ['core/storage','core/state','core/api','views/basement/postAction',
    ...['helpers','state','scheduler','timerSnapshot','timerForecastView','timerForecast','events','sections/timer'].map(n=>'views/settings/'+n)]) {
  vm.runInContext(fs.readFileSync('web/'+path+'.js','utf8'),ctx,{filename:path});
}
const setup=`
  const {config,week}=${JSON.stringify(data)};
  const dialog=$('timerForecastDialog'),output=$('timerForecastResult'),status=$('timerForecastStatus'),warn=$('timerForecastWarning');
  const filter=$('timerForecastFilter'),back=$('timerForecastBack'),body=$('timerForecastBody');
  const button=(key,value)=>({target:{closest:q=>q==='[data-'+key+']'?{dataset:{forecastCheck:String(value)}}:null}});
  const open=()=>onSettingsClick(button('timer-forecast')),close=()=>$('timerForecastClose').click();
  const refresh=()=>$('timerForecastRefresh').click(),check=i=>output.click(button('forecast-check',i));
  const pending=()=>{let resolve;const promise=new Promise(yes=>{resolve=yes});return {promise,resolve}};
  const response=(value,status=200)=>({status,ok:status===200,json:async()=>value,text:async()=>String(value)});
  const calls=[],safe={client_type:'Official',game_day:'2026-01-04',post_action:'无',warnings:[],risks:[],
    budget:{medicine:2,stone:0,recruit:0,unknown:false,expiring:false,expedited:false,shopping:false,unlimited:false},
    rows:[{status:'ready',type:'Fight',detail:'1-7 <img src=x>'},{status:'skipped',type:'UserDataUpdate',detail:'本周已扫描'}]};
  const after={seconds:60,at:'2026-01-05 04:00:00+08:00',status:'risk',
    summary:{...safe,game_day:'2026-01-05',risks:['复刻连战 <script>'],warnings:['检查 <img>']}};
  const detail={revision:4,slot_index:0,mode:'follow',profile_name:config.slots[0].profile_name,at:'2026-01-05 03:59+08:00',
    status:'eligible',summary:safe,blocked:false,after_wait:after};
  const latest=()=>response(week);
  let transport=latest;
  globalThis.fetch=async(url,opts)=>{
    if(url==='/api/scheduler/history')return response([]);
    if(url==='/api/scheduler' && !opts.method)return response(config);
    calls.push({url,...opts});return transport(calls.at(-1));
  };
  state.currentView='settings';state.profile={name:'never-send-draft'};
  wireTimerForecast();await loadSchedulerConfig();stored.length=0;
`;
let finished=false;
process.on('beforeExit',()=>assert.ok(finished,'unresolved forecast promise'));
vm.runInContext('(async()=>{'+setup+test+'})()',ctx).then(()=>{finished=true}).catch(err=>{
  finished=true;console.error(err);process.exitCode=1;
});
"""


@unittest.skipUnless(shutil.which("node"), "node is not available")
class TimerForecastUITest(unittest.TestCase):
    def js(self, test):
        payload = json.dumps(dict(data=fixture(), test=test), default=vars)
        result = subprocess.run(["node", "-e", HARNESS], input=payload, cwd=ROOT, capture_output=True,
                                encoding="utf-8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_server_calendar_conflict_filter_and_cross_day_comparison_are_read_only(self):
        self.js(r"""
        globalThis.isRunnerBusy=()=>true;
        assert.match(renderTimerSection(),/data-timer-forecast[^>]+>预览未来七天/);
        const original=JSON.stringify(schedulerPayload());await open();
        assert.ok(dialog.open);assert.match(warn.textContent,/执行保护/);assert.match(status.textContent,/候选 2 次 · 同分钟冲突 1 次/);
        for(const part of ['&lt;img','仅一次','强启','含启动命令','周一','周二','UTC+09:00','定时 1 优先','时钟跳过或重复',
            '跟随配置','固定快照','已有记录','未选择执行日','单次日期无效','已过期','预览范围之后','时间或星期无效']) {
          assert.ok(output.innerHTML.includes(part),part);
        }
        assert.doesNotMatch(output.innerHTML,/<img|hidden-source|private-|b{32}|never-send/);
        for(const i of [1,3,4,-1,100])await check(i);
        assert.equal(calls.length,1);filter.click();assert.equal(filter['aria-pressed'],'true');
        assert.doesNotMatch(output.innerHTML,/周二/);assert.match(output.innerHTML,/data-forecast-check="0"/);
        body.scrollTop=120;transport=()=>response(detail);await check(0);
        assert.equal(calls[1].url,'/api/scheduler/forecast/0?revision=4&at=2026-01-05%2003%3A59%2B08%3A00');
        assert.equal(warn.textContent,'');assert.equal(body.scrollTop,0);assert.equal(focused.at(-1),'timerForecastBack');
        for(const part of ['游戏日 2026-01-04','游戏日 2026-01-05','1-7','本周已扫描','理智药 2 瓶','等待 60 秒后',
            '需要手动确认','容器可能已启动','消耗不相加','&lt;script&gt;']) {
          assert.ok(output.innerHTML.includes(part),part);
        }
        assert.doesNotMatch(output.innerHTML,/<img|<script>|data-forecast-check|private-/);
        back.click();assert.equal(body.scrollTop,120);assert.equal(focused.at(-1),'[data-forecast-check="0"]');
        assert.equal(filter['aria-pressed'],'true');filter.click();
        transport=()=>response({revision:4,slot_index:1,at:'2026-01-06 03:59+09:00',mode:'snapshot',profile_name:'daily',
          blocked:true,status:'binding',summary:null});await check(2);
        assert.match(output.innerHTML,/来源身份不符/);assert.match(warn.textContent,/保护/);
        close();assert.equal(alarms.size,0);assert.equal(focused.at(-1),'[data-timer-forecast]');
        assert.equal(output.innerHTML+warn.textContent+status.textContent,'');assert.equal(timerForecast,null);
        assert.equal(JSON.stringify(schedulerPayload()),original);assert.equal(stored.length,0);
        for(const call of calls){assert.ok(!call.method&&!call.body);assert.equal(call.cache,'no-store');
          assert.equal(call.redirect,'error');assert.doesNotMatch(JSON.stringify(call),/never-send|private-|X-MAA|b{32}/)}
        """)

    def test_host_only_forecast_explains_skipped_container_launch(self):
        self.js(r"""
        await open();
        const summary={...safe,rows:[{type:'Yituliu',status:'ready',detail:'同步练度'}]};
        transport=()=>response({...detail,summary,skip_launch:true,after_wait:undefined});
        await check(0);
        assert.match(output.innerHTML,/跳过容器启动命令和等待/);
        assert.doesNotMatch(output.innerHTML,/等待 60 秒后/);
        """)

    def test_refresh_back_close_and_old_responses_cannot_restore_a_stale_queue(self):
        self.js(r"""
        const old=pending();transport=()=>old.promise;const opening=open();await Promise.resolve();
        transport=latest;await refresh();assert.ok(calls[0].signal.aborted);
        old.resolve(response('secret',409));await opening;assert.match(status.textContent,/候选/);
        const queue=pending();transport=()=>queue.promise;const waiting=check(0);back.click();
        assert.ok(calls.at(-1).signal.aborted);transport=()=>response({...detail,after_wait:{...after,status:'eligible',summary:safe}});
        await check(0);queue.resolve(response(detail));await waiting;
        assert.match(output.innerHTML,/摘要不变/);assert.equal(output.innerHTML.split('<section>').length,2);
        assert.doesNotMatch(output.innerHTML,/复刻连战/);back.click();
        const late=pending();transport=()=>late.promise;const reading=check(0);dialog.close();
        assert.ok(calls.at(-1).signal.aborted);transport=latest;await open();dialog.listeners.close();
        late.resolve(response(detail));await reading;assert.match(status.textContent,/候选/);
        [...alarms][0]();assert.match(warn.textContent,/超过一分钟/);
        invalidateTimerForecast('事件断开');assert.equal(alarms.size,0);assert.equal(output.innerHTML,'');
        assert.equal(status.textContent,'事件断开');state.eventsDisconnected=true;await refresh();
        assert.match(warn.textContent,/连接已断开/);close();assert.equal(stored.length,0);
        """)

    def test_wait_for_save_use_its_revision_and_do_not_read_rejected_drafts(self):
        self.js(r"""
        const put=pending();transport=()=>put.promise;
        const change={dataset:{timerMinute:'0'},value:'59'};updateTimerField(change);
        const saving=syncTimersToScheduler(change),reading=open();await Promise.resolve();
        assert.equal(calls.length,1);assert.equal(calls[0].method,'PUT');
        invalidateTimerForecast('own save');transport=()=>response({...week,revision:5});
        put.resolve(response({...config,revision:5}));await Promise.all([saving,reading]);
        assert.equal(calls[1].url,'/api/scheduler/forecast?revision=5');assert.match(status.textContent,/候选/);
        state.postAction={type:'exit_game'};await check(0);assert.equal(calls.length,2);assert.equal(output.innerHTML,'');close();
        transport=()=>response('private-command',400);await syncTimersToScheduler();await open();
        assert.equal(calls.length,3);assert.match(status.textContent,/未保存/);assert.ok(!schedulerConflict);close();
        await loadSchedulerConfig();SETTINGS_STATE.timers[2].hour=21;await open();assert.equal(calls.length,3);close();
        """)

    def test_changed_revision_source_inputs_or_post_action_during_fetch_drop_result(self):
        self.js(r"""
        for(const change of [()=>schedulerRequest++,()=>schedulerRevision++,()=>schedulerSave=Promise.resolve(),
            ()=>schedulerBindings=schedulerBindings.slice(),()=>SETTINGS_STATE.timers[2].minute=35,
            ()=>state.postAction={type:'stop_redroid'},()=>schedulerConflict=true]){
          await loadSchedulerConfig();transport=latest;await open();const pendingDetail=pending();
          transport=()=>pendingDetail.promise;const reading=check(0);change();pendingDetail.resolve(response(detail));
          await reading;assert.match(status.textContent,/已变化/);assert.equal(output.innerHTML,'');close();
        }
        """)

    def test_unconfigured_first_candidate_and_background_reload_cannot_promote_a_conflict(self):
        self.js(r"""
        config.slots[0].profile_name=week.slots[0].profile_name='';await loadSchedulerConfig();await open();
        assert.match(output.innerHTML,/未配置/);assert.doesNotMatch(output.innerHTML,/data-forecast-check="1"/);
        transport=()=>response({...detail,profile_name:'',status:'missing',summary:null,after_wait:undefined});
        await check(0);assert.match(output.innerHTML,/来源已缺失/);assert.doesNotMatch(output.innerHTML,/预检通过/);
        await loadSchedulerConfig();syncTimerForecast();assert.equal(output.innerHTML,'');assert.match(status.textContent,/已变化/);
        let cancel=false;dialog.listeners.cancel({preventDefault(){cancel=true}});assert.ok(cancel&&!dialog.open);
        assert.equal(alarms.size,0);assert.equal(focused.at(-1),'[data-timer-forecast]');assert.equal(calls.length,2);
        """)

    def test_never_present_a_partial_or_inconsistent_calendar_as_an_empty_week(self):
        self.js(r"""
        for(const change of [d=>d.slots.pop(),d=>d.rows.pop(),d=>d.notices.pop(),d=>d.revision++,d=>d.enabled=false,
          d=>d.slots[1].mode='follow',d=>d.slots[1].profile_name='other',d=>d.rows[0].offset=null,d=>d.rows[1].winner=1,
          d=>d.rows[1].status='candidate',d=>d.rows.reverse(),d=>d.notices[0].status='constructor',
          d=>d.notices[1].scheduled_at='<img>',d=>d.start='2026-01-05 30:00',d=>d.until='2026-01-13 03:00',
          d=>d.rows[0].scheduled_at='2026-01-05 04:59',d=>d.slots[1].force_start=false,d=>d.slots[0].launch=false]){
          const broken=JSON.parse(JSON.stringify(week));change(broken);transport=()=>response(broken);
          await open();assert.equal(output.innerHTML,'');assert.match(status.textContent,/不完整/);close();
        }
        config.enabled=false;await loadSchedulerConfig();transport=()=>response({...week,slots:[],rows:[],notices:[],enabled:false});
        await open();assert.match(status.textContent,/总开关已关闭/);assert.ok(filter.hidden);close();
        delete config.revision;await loadSchedulerConfig();await open();assert.ok(!dialog.open);
        assert.match(renderTimerSection(),/data-timer-forecast[^>]+disabled/);
        """)

    def test_queue_identity_wait_and_budget_are_validated_before_rendering_either_card(self):
        self.js(r"""
        for(const change of [d=>d.revision++,d=>d.slot_index++,d=>d.mode='snapshot',d=>d.profile_name='daily',d=>d.at=d.at.slice(0,16),
            d=>d.status='__proto__',d=>d.summary=null,d=>d.summary.risks.push('blocked'),d=>d.summary.budget.medicine=-1,
            d=>delete d.after_wait,d=>d.after_wait.seconds=50,d=>d.after_wait.at='2026-01-05 04:00:00+09:00',
            d=>d.after_wait.summary.rows[0].status='unknown',d=>d.after_wait.summary=null]){
          const broken=JSON.parse(JSON.stringify(detail));change(broken);transport=latest;await open();
          transport=()=>response(broken);await check(0);assert.equal(output.innerHTML,'');assert.match(status.textContent,/不完整/);close();
        }
        """)

    def test_errors_redacted_no_write_retry_or_revision_change(self):
        self.js(r"""
        for(const code of [400,404,409,428,500]){
          const before=calls.length;transport=()=>response('private-raw-body <img>',code);await open();
          assert.equal(calls.length,before+1);assert.equal(output.innerHTML,'');assert.doesNotMatch(status.textContent,/private-|<img>/);
          assert.ok(!schedulerConflict);assert.equal(schedulerRevision,4);close();
        }
        transport=latest;await open();transport=()=>response('private-change',409);await check(0);
        assert.equal(output.innerHTML,'');assert.match(status.textContent,/已占用.*刷新/);assert.ok(back.hidden);
        assert.ok(!schedulerConflict);assert.equal(calls.length,7);assert.equal(stored.length,0);
        """)
