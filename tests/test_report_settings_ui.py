"""Real metadata and settings controls, deferred requests, no live API calls."""
from pathlib import Path
import shutil
import subprocess
import unittest

from test_run_monitor_ui import BOOT, BODY


INIT = r"""
state.currentView='settings';
const node=$('reportPreviewText');node.isConnected=true;
const warnings=[], SETTINGS_STATE={notification:defaultNotificationState()};
function showNotice(message){warnings.push(message)}
function renderSettingsView(){}
"""


@unittest.skipUnless(shutil.which('node'), 'node is not available')
class ReportSettingsTest(unittest.TestCase):
    def js(self, code):
        boot = BOOT.replace("'views/basement/runMonitor'", "'views/basement/runMonitor',"
                            "'views/settings/helpers','views/settings/sections/notification'")
        result = subprocess.run(['node', '-e', boot], input=INIT+BODY+code+'\n})();',
                                cwd=Path(__file__).resolve().parents[1], capture_output=True, encoding='utf-8', timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'done')

    def test_decline_bind_stale_scope_and_explicit_save(self):
        self.js(r"""
        const c=SETTINGS_STATE.notification;
        for(const key of ['send_daily','send_dispatch','send_anomalies','send_advance','filter_history']) {
          assert.equal(c[key],false);assert.equal(mergeNotificationState({[key]:'false'})[key],false);
        }
        assert.equal(c.advance_minutes,5);assert.equal(c.history_minutes,0);
        assert.equal(c.quiet_mode,'adaptive');assert.equal(c.quiet_repeat_minutes,0);
        assert.equal(mergeNotificationState({}).quiet_after_minutes,30);
        Object.assign(c,{quiet_mode:'fixed',quiet_after_minutes:1,quiet_repeat_minutes:''});
        await saveNotificationConfig();assert.equal(calls.length,0);assert.ok(warnings.length);
        warnings.length=0;c.quiet_repeat_minutes=5;assert.ok(validQuietTimes(c));
        c.send_advance=true;window.confirm=()=>false;bindReports();await testNotificationConfig();await saveNotificationConfig();
        assert.equal(c.report_profile,'');assert.equal(calls.length,0);assert.ok(warnings.length);
        window.confirm=()=>true;bindReports();assert.equal(c.report_profile,'test');assert.equal(calls.length,0);
        profileSession={...profileSession};await saveNotificationConfig();assert.equal(calls.length,0);
        bindReports();const pending=saveNotificationConfig();
        const {url,options,resolve}=calls[0];assert.equal(url,'/api/notifications');assert.equal(options.method,'PUT');
        assert.deepEqual(options.headers,{'If-Match':'"saved"','X-MAA-Tools-Identity':toolsIdentity});
        const data=JSON.parse(options.body);assert.ok(data.send_advance && !data.enabled && !data.report_identity);
        resolve({...data,report_identity:'private'});await pending;
        assert.ok(!reportBinding && !SETTINGS_STATE.notification.report_identity);
        const edit=saveNotificationConfig();assert.deepEqual(calls[1].options.headers,{});
        calls[1].resolve(data);await edit;
        """)

    def test_saved_history_preview_ignores_drafts_and_rejects_old_or_malformed_counts(self):
        self.js(r"""
        reportRevision='old';
        const text=$('notificationHistoryPreview');text.isConnected=true;
        SETTINGS_STATE.notification.webhook.url='private';
        const data={cached:10,recent:6,eligible:4,attached:3,limit:3,minutes:15,active:true,
          filtered:true,pattern:true,timeout:false};
        const read=previewNotificationHistory(),{url,options,resolve}=calls[0];
        assert.equal(url,'/api/notifications/history-preview');
        assert.equal(options.cache,'no-store');assert.ok(!options.method&&!options.body);
        assert.deepEqual(options.headers,{'X-MAA-Report-Revision':'old'});
        resolve({...data,extra:'private'});await read;
        assert.match(text.textContent,/缓存 10 条.*15 分钟.*6 条.*4 条.*附带 3 条/);
        assert.doesNotMatch(text.textContent,/private/);
        assert.match(historyPreviewText({...data,timeout:true}),/已超时/);
        assert.match(historyPreviewText({...data,limit:0,attached:0}),/不附带/);
        const bad=previewNotificationHistory();calls.at(-1).resolve({...data,attached:5});await bad;
        assert.match(text.textContent,/不可用/);
        const late=previewNotificationHistory();reportRevision='new';calls.at(-1).resolve(data);await late;
        assert.match(text.textContent,/不可用/);
        clearReportPreview();assert.equal(text.textContent,'');assert.ok(text.hidden && !timers.size);
        """)

    def test_preview_context_timeout_late_responses_and_no_credentials(self):
        self.js(r"""
        SETTINGS_STATE.notification.webhook.url='private';
        const first=previewReport(),second=previewReport();
        assert.ok(calls[0].options.signal.aborted);
        const {url,options}=calls[1];assert.equal(url,'/api/notifications/preview?profile_name=test');
        assert.ok(!options.method && !options.body);assert.equal(options.cache,'no-store');
        assert.deepEqual(options.headers,{'If-Match':'"saved"','X-MAA-Tools-Identity':toolsIdentity});
        calls[1].resolve({message:'<img> good'});await second;
        calls[0].resolve({message:'late'});await first;
        assert.match(node.textContent,/仅预览.*不发送\n<img> good/);assert.equal(node.innerHTML,'');
        [...timers.values()][0].fn();assert.ok(node.hidden && !node.textContent && !timers.size);
        const stale=previewReport();profileSession={...profileSession};calls.at(-1).resolve({message:'private'});await stale;
        assert.doesNotMatch(node.textContent,/private/);
        const slow=previewReport();[...timers.values()][0].fn();calls.at(-1).resolve({message:'secret'});await slow;
        assert.doesNotMatch(node.textContent,/secret/);
        const hidden=previewReport();clearReportPreview();calls.at(-1).resolve({message:'private'});await hidden;
        assert.equal(node.textContent,'');assert.equal(timers.size,0);
        state.eventsDisconnected=true;await previewReport();assert.equal(calls.length,5);
        """)
