"""Use the real monitor scope, profile edits and a deferred mock request queue."""
import shutil
import subprocess
import unittest
from pathlib import Path

from test_run_monitor_ui import BODY, BOOT


INIT = r"""
dailyPanel = {session:profileSession,previous:false};
const root=$('dailyContent'), label=$('dailyStatus');
const slot={at:'2026-12-27 06:00',offset:'+08:00',slot:2,dispatch:'dispatched'};
const sample={as_of,identity:toolsIdentity,day:'2026-12-27',
  runs:{total:3,completed:1,partial:1,failed:1,duration_seconds:185,duration_samples:2,login_expired:2,login_recovered:1},
  causes:{login_expired:1,missing_receipt:1},recruit:{confirm:3},infrast:{completed:1},
  fight:{sessions:2,battles:3,rounds:2,sanity:18,stone:0,medicine:null,expiring_medicine:1,unknown:['medicine','sanity'],
    drops:[{name:'固源岩',quantity:2},{name:'<img>',quantity:3}],uncertain_rounds:true},
  schedule:{enabled:true,blocked:true,next:slot,rows:[{...slot,outcome:'completed',recovered:true},
    {...slot,slot:3,dispatch:'conflict'},{...slot,slot:4,dispatch:'expired'},{...slot,slot:5,dispatch:'unverified'},
    {...slot,slot:6,dispatch:'unclaimed'},{...slot,slot:7,outcome:'failed',cause:'login_expired'},slot]}};
"""


@unittest.skipUnless(shutil.which('node'), 'node is not available')
class DailyOverviewUI(unittest.TestCase):
    def js(self, code):
        boot = BOOT.replace("'views/basement/runMonitor'", "'views/basement/runMonitor','views/basement/dailyOverview'")
        result = subprocess.run(['node', '-e', boot], cwd=Path(__file__).resolve().parents[1],
                                input=BODY + INIT + code + '\n})();', capture_output=True, encoding='utf-8', timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'done')

    def test_outcomes_consumption_and_untrusted_fields(self):
        self.js(r"""
        const read=refreshDaily();const {url,options}=calls[0];
        assert.equal(url,'/api/execution/daily?profile_name=test&identity='+toolsIdentity+'&previous=false');
        assert.deepEqual(options.headers,{'If-Match':'"saved"'});assert.ok(!options.method && !options.body);
        assert.equal(options.cache,'no-store');calls[0].resolve(sample);await read;
        for(const s of ['理智 至少 18','药剂 未知','源石 0','有结算待核对','固源岩 × 2','&lt;img&gt;',
          '平均 1 分 33 秒','定时登录失效 2 轮','公招确认信号 3','同分钟冲突','已错过单次定时','当时计划待核对',
          '未见触发','已派发 · 失败 · 登录认证失效','恢复后完成','已派发 · 结果待核对','下一候选','UTC+08:00']) {
          assert.ok(root.innerHTML.includes(s),s);
        }
        assert.doesNotMatch(root.innerHTML,/<img>/);assert.equal(timers.size,1);
        const invalid=dailyContent({runs:{completed:'<secret>',duration_seconds:'<secret>'},causes:{secret:1},
          schedule:{rows:[{...slot,dispatch:'__proto__',outcome:'completed'},{...slot,outcome:'constructor',cause:'<secret>'},
          {...slot,dispatch:'expired',at:'<secret>'},{...slot,outcome:'completed',cause:'task_error'}]}},false);
        assert.doesNotMatch(invalid,/secret|constructor|__proto__|已错过单次|dailyDone/);
        assert.match(invalid,/作战账本不可用/);assert.match(invalid,/逐轮记录不可用/);
        """)

    def test_clock_conflicts_are_not_silent_zero_or_an_expired_dispatch(self):
        self.js(r"""
        const data={...sample, runs:{total:0,completed:0,clock_conflicts:2},
          schedule:{rows:[{...slot,dispatch:'clock',outcome:'completed'}]}};
        const content=dailyContent(data,false);
        assert.match(content,/2 轮时间待核/);assert.match(content,/主机时刻有歧义/);
        assert.doesNotMatch(content,/暂无真实轮次|已错过单次|dailyDone/);
        data.runs.clock_conflicts='<secret>';
        assert.doesNotMatch(dailyContent(data,true),/secret/);
        """)

    def test_late_days_close_hide_and_disconnect_clear_everything(self):
        self.js(r"""
        const first=refreshDaily(),second=refreshDaily(true);assert.ok(calls[0].options.signal.aborted);
        assert.ok(calls[1].url.endsWith('previous=true'));calls[1].resolve({...sample,day:'2026-12-26'});await second;
        calls[0].resolve(sample);await first;assert.match(label.textContent,/2026-12-26/);assert.doesNotMatch(root.innerHTML,/下一候选/);
        document.hidden=true;pauseDaily();await refreshDaily();assert.equal(root.innerHTML,'');assert.equal(calls.length,2);
        document.hidden=false;const stale=refreshDaily();state.eventsDisconnected=true;pauseDaily('断开');
        calls.at(-1).resolve(sample);await stale;assert.equal(root.innerHTML,'');assert.match(label.textContent,/断开/);
        state.eventsDisconnected=false;const last=refreshDaily();closeDaily();calls.at(-1).resolve(sample);await last;
        assert.equal(root.innerHTML,'');assert.equal(timers.size,0);
        """)

    def test_no_cross_session_or_stale_success(self):
        self.js(r"""
        for (const wrong of [{identity:'other'},{day:'2026-02-29'},{as_of:'invalid'}]) {
          const read=refreshDaily();calls.at(-1).resolve({...sample,...wrong});await read;
          assert.equal(root.innerHTML,'');assert.match(label.textContent,/已清除/);
        }
        const timed=refreshDaily();timers.get(dailyPanel.expiry).fn();calls.at(-1).resolve(sample);await timed;
        assert.match(label.textContent,/超时/);assert.equal(root.innerHTML,'');
        const old=refreshDaily();profileSession.tag='edited';calls.at(-1).resolve(sample);await old;assert.equal(root.innerHTML,'');
        const failed=refreshDaily();calls.at(-1).reject({status:412,message:'private'});await failed;
        assert.match(label.textContent,/重新载入/);assert.doesNotMatch(label.textContent,/private/);
        const switched=refreshDaily();profileSession={...profileSession};calls.at(-1).resolve(sample);await switched;
        const n=calls.length;await refreshDaily();assert.equal(calls.length,n);assert.equal(root.innerHTML,'');
        """)

    def test_watch_only_for_same_active_step_without_control_actions(self):
        self.js(r"""
        const active=projectRun(run),watch={order:1,attempt:1,kind:'Infrast',quiet_seconds:1260,threshold_seconds:1200,samples:6,p90_seconds:337};
        assert.match(monitorQuiet(active,watch),/连续 21 分钟未见新进展.*P90 为 337 秒.*不代表卡死/);
        for(const edit of [{kind:'Recruit'},{attempt:2},{quiet_seconds:1199},{quiet_seconds:'<tag>'},{threshold_seconds:0}]) {
          assert.equal(monitorQuiet(active,{...watch,...edit}),'');
        }
        for(const edit of [{simulated:true},{status:'failed'},{steps:[]},{steps:[step,step]}]) {
          assert.equal(monitorQuiet({...active,...edit},watch),'');
        }
        assert.equal(calls.length,0);
        """)
