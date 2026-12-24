import shutil
import subprocess
import unittest
from pathlib import Path


@unittest.skipUnless(shutil.which("node"), "node is not available")
class TimerSettingsTest(unittest.TestCase):
    def run_timer_script(self, source):
        script = r"""
        const fs = require('fs'), vm = require('vm'), assert = require('node:assert/strict');
        const context = vm.createContext({
          window: {}, assert, console,
          MaaStorage: { get: () => null, readObject: () => null, pick: () => ({}), writeObject() {} },
          renderSettingsView() {},
        });
        const files = ['helpers', 'state', 'scheduler', 'events', 'sections/timer'];
        for (const name of ['web/core/state.js', ...files.map(f => 'web/views/settings/' + f + '.js')]) {
          vm.runInContext(fs.readFileSync(name, 'utf8'), context, {filename: name});
        }
        context.showError = error => { throw error; };
        const test = fs.readFileSync(0, 'utf8');
        vm.runInContext(`(async () => {${test}})()`, context).then(
          () => console.log('completed'),
          err => { console.error(err); process.exitCode = 1; }
        );
        """
        result = subprocess.run(
            ["node", "-e", script], cwd=Path(__file__).resolve().parents[1], input=source,
            capture_output=True, text=True, encoding="utf-8", timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("completed", result.stdout, "Node exited with an unresolved test promise")

    def test_weekday_and_once_edits_history_and_stale_tab(self):
        self.run_timer_script(r"""
            let backend = {
              enabled: true, emulator_launch: { wait_seconds: 0 },
              slots: [
                { enabled: true, time: '08:05', profile_name: 'a', force_start: true, start_emulator: false },
                { enabled: true, time: '22:10', profile_name: 'b', weekdays: [], once: true }
              ]
            };
            async function api(url, options) {
              if (url === '/api/scheduler/history') return [{
                scheduled_at: '2026-01-05 08:05', slot_index: 0, profile_name: '<bad>',
                status: 'busy', message: '<img onerror=x>'
              }];
              assert.equal(url, '/api/scheduler');
              if (options?.method === 'PUT') backend = JSON.parse(options.body);
              return backend;
            }
            globalThis.api = api;
            state.profile = { name: 'a' };
            SETTINGS_STATE.configs = ['a', 'b'];
            await loadSchedulerConfig();
            const html = renderTimerSection();
            assert.match(html, /强制定时启动会中断当前任务/);
            assert.match(html, /任务忙碌/);
            assert.match(html, /&lt;bad&gt;/);
            assert.doesNotMatch(html, /<img onerror/);
            assert.match(html, /data-timer-once="1" checked/);
            assert.match(html, /未选择执行日/);
            assert.equal(html.split('data-timer-weekday="0"').length - 1, 7);
            assert.deepEqual(SETTINGS_STATE.timers[0].weekdays, [0,1,2,3,4,5,6]);
            assert.deepEqual(SETTINGS_STATE.timers[1].weekdays, []);

            const tuesday = { dataset: {timerWeekday: '0'}, value: '1', type: 'checkbox', checked: false };
            updateTimerField(tuesday); // Browser input and change events must be idempotent.
            updateTimerField(tuesday);
            const once = { dataset: {timerOnce: '0'}, type: 'checkbox', checked: true };
            updateTimerField(once);
            await syncTimersToScheduler(once);
            assert.deepEqual(backend.slots[0].weekdays, [0,2,3,4,5,6]);
            assert.equal(backend.slots[0].once, true);
            assert.equal(backend.slots[0].time, '08:05');
            assert.equal(backend.slots[0].start_emulator, false);
            assert.equal(backend.slots[1].force_start, false);
            assert.equal(backend.emulator_launch.wait_seconds, 0);

            backend.slots[0].enabled = false; // Triggered while this tab was idle.
            await syncTimersToScheduler();
            assert.equal(backend.slots[0].enabled, false);
            assert.equal(SETTINGS_STATE.timers[0].enabled, false);
            const rearm = { dataset: {timerEnabled: '0'}, type: 'checkbox', checked: true };
            updateTimerField(rearm);
            await syncTimersToScheduler(rearm);
            assert.equal(backend.slots[0].enabled, true);
            assert.equal(backend.revision, 0);
        """)

    def test_server_dates_history_and_unconfigured_slots(self):
        self.run_timer_script(r"""
            const backend = {
              revision: 10, enabled: true,
              slots: [
                { enabled: true, once: true, time: '08:05', once_at: '2026-01-05 08:05', profile_name: 'a' },
                { enabled: true, once: true, time: '08:05', once_at: null, weekdays: [], profile_name: '' },
                { enabled: true, time: '08:05', profile_name: '<missing>' }
              ]
            };
            globalThis.api = async url => url === '/api/scheduler' ? backend :
              ['conflict', 'expired', 'review'].map((status, slot_index) => ({
                status, slot_index, scheduled_at: '2026-01-02 08:05', message: '<unsafe>'
              }));
            state.profile = { name: 'a' };
            SETTINGS_STATE.configs = ['a'];
            await loadSchedulerConfig();
            const html = renderTimerSection();
            assert.match(html, /服务器本地时间/);
            assert.match(html, /失败也不补位/);
            assert.match(html, /单次执行.*2026-01-05 08:05/);
            assert.match(html, /data-dispatch-status="conflict">同分钟冲突/);
            assert.match(html, /data-dispatch-status="expired">已过期/);
            assert.match(html, /data-dispatch-status="review">待复核/);
            assert.match(html, /&lt;unsafe&gt;/);
            const empty = timerRow(SETTINGS_STATE.timers[1], 1);
            assert.match(empty, /value="" selected>未配置/);
            assert.match(empty, /未配置，无法派发/);
            assert.match(empty, /未选择执行日/);
            assert.doesNotMatch(empty, /待服务器确认|<time|value="a" selected/);
            assert.match(html, /配置缺失：&lt;missing&gt;/);
            assert.doesNotMatch(html, /<missing>/);
            backend.enabled = false;
            await loadSchedulerConfig();
            assert.equal(SETTINGS_STATE.timers[0].enabled, false);
            assert.doesNotMatch(renderTimerSection(), /2026-01-05 08:05/);
        """)

    def test_serialized_revision_and_server_date_ignore_late_replies(self):
        self.run_timer_script(r"""
            const puts = [], replies = [];
            globalThis.api = async (url, options) => {
              if (url === '/api/scheduler/history') return [];
              if (!options) return { revision: 7, enabled: true, slots: [
                { enabled: true, once: true, time: '09:00', once_at: '2026-05-06 09:00', profile_name: 'a' }
              ] };
              const body = JSON.parse(options.body);
              puts.push(body);
              return new Promise(resolve => replies.push((revision, date) => {
                body.slots[0].once_at = date;
                resolve({ ...body, revision });
              }));
            };
            const minute = value => ({ dataset: { timerMinute: '0' }, type: 'number', value });
            const save = value => {
              const target = minute(value);
              updateTimerField(target);
              return syncTimersToScheduler(target);
            };
            state.currentView = 'settings';
            SETTINGS_STATE.configs = ['a'];
            await loadSchedulerConfig();
            const first = save('01'), second = save('02');
            await Promise.resolve();
            assert.equal(puts.length, 1);
            assert.equal(puts[0].slots[0].time, '09:01');
            assert.equal(puts[0].revision, 7);
            assert.ok(!('once_at' in puts[0].slots[0]));
            assert.doesNotMatch(renderTimerSection(), /2026-05-06 09:00/);
            replies.shift()(8, '2026-05-07 09:01');
            await first;
            assert.equal(puts[1].revision, 8);
            assert.equal(puts[1].slots[0].time, '09:02');
            assert.equal(SETTINGS_STATE.timers[0].minute, '02');
            assert.doesNotMatch(renderTimerSection(), /2026-05-07 09:01/);
            replies.shift()(9, '2026-05-08 09:02');
            await second;
            assert.match(renderTimerSection(), /2026-05-08 09:02/);

            const third = save('03');
            await Promise.resolve();
            updateTimerField(minute('04')); // input happened, but change has not yet fired
            replies.shift()(10, '2026-05-09 09:03');
            await third;
            assert.equal(SETTINGS_STATE.timers[0].minute, '04');
            assert.doesNotMatch(renderTimerSection(), /2026-05-09 09:03/);
            const fourth = save('04');
            await Promise.resolve();
            assert.equal(puts[3].revision, 10);
            replies.shift()(11, '2026-05-10 09:04');
            await fourth;
            assert.match(renderTimerSection(), /2026-05-10 09:04/);
        """)

    def test_late_refresh_cannot_replace_an_edit_or_its_revision(self):
        self.run_timer_script(r"""
            const original = { revision: 0, enabled: true, slots: [
              { enabled: true, time: '09:00', profile_name: 'a' }
            ] };
            let start, finish;
            const started = new Promise(resolve => { start = resolve; });
            const attempts = [];
            globalThis.api = async (url, options) => {
              if (url === '/api/scheduler/history') return [];
              if (!options && schedulerRevision === null) return original;
              if (!options) return new Promise(resolve => { finish = resolve; start(); });
              const body = JSON.parse(options.body);
              attempts.push(body.revision);
              return { ...body, revision: body.revision + 1 };
            };
            await loadSchedulerConfig();
            const refresh = loadSchedulerConfig();
            await started;
            const hour = { dataset: { timerHour: '0' }, type: 'number', value: '17' };
            updateTimerField(hour);
            await syncTimersToScheduler(hour);
            finish(original);
            await refresh;
            assert.equal(SETTINGS_STATE.timers[0].hour, '17');
            await syncTimersToScheduler();
            assert.deepEqual(attempts, [0, 1]);
        """)

    def test_conflict_blocks_queue_and_edits_until_reload(self):
        self.run_timer_script(r"""
            let backend = { revision: 12, enabled: true, slots: [
              { enabled: true, once: true, time: '09:00', once_at: '2026-05-06 09:00', profile_name: 'a' }
            ] };
            const controls = [{timerEnabled: '0'}, {settingsFlag: 'forceStart'},
              {settingsField: 'emulatorLaunchCommand'}, {settingsField: 'adbPath'}]
              .map(dataset => ({ dataset, disabled: false }));
            globalThis.document = { getElementById: () => ({
              classList: { toggle() {} }, querySelectorAll: () => controls
            }) };
            const errors = [], attempts = [];
            globalThis.showError = error => errors.push(error.message);
            globalThis.api = async (url, options) => {
              if (url === '/api/scheduler/history') return [];
              if (!options) return backend;
              const body = JSON.parse(options.body);
              attempts.push(body.revision);
              if (body.revision !== backend.revision) throw Object.assign(new Error('stale'), { status: 409 });
              return backend = { ...body, revision: body.revision + 1 };
            };
            await loadSchedulerConfig();
            backend.revision++;
            backend.slots[0].enabled = false; // consumed while the page was idle
            const first = syncTimersToScheduler();
            SETTINGS_STATE.emulatorLaunchWait = 5;
            await Promise.all([first, syncTimersToScheduler()]);
            assert.deepEqual(attempts, [12]);
            assert.equal(errors.length, 1);
            assert.match(errors[0], /冲突.*重新载入/);
            assert.match(renderTimerSection(), /role="alert"[\s\S]*重新载入/);
            syncSettingsEditingLock();
            assert.deepEqual(controls.map(c => c.disabled), [true, true, true, false]);
            await syncTimersToScheduler();
            assert.deepEqual(attempts, [12]);
            await loadSchedulerConfig();
            syncSettingsEditingLock();
            assert.ok(controls.every(c => !c.disabled));
            assert.equal(SETTINGS_STATE.timers[0].enabled, false);
            assert.doesNotMatch(renderTimerSection(), /版本冲突|2026-05-06 09:00/);
            const rearm = { dataset: {timerEnabled: '0'}, type: 'checkbox', checked: true };
            updateTimerField(rearm);
            await syncTimersToScheduler(rearm);
            assert.deepEqual(attempts, [12, 13]);
            assert.equal(backend.slots[0].enabled, true);
        """)
