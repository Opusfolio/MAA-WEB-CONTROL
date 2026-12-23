import shutil
import subprocess
import unittest
from pathlib import Path


class TimerSettingsTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node is not available")
    def test_weekday_and_once_edits_history_and_stale_tab(self):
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
        vm.runInContext(`
          (async () => {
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
          })()
        `, context).catch(err => { console.error(err); process.exitCode = 1; });
        """
        result = subprocess.run(
            ["node", "-e", script], cwd=Path(__file__).resolve().parents[1],
            capture_output=True, text=True, encoding="utf-8", timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
