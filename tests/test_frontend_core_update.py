from __future__ import annotations

import shutil
import subprocess
import textwrap
import unittest
from pathlib import Path


class FrontendCoreUpdateTest(unittest.TestCase):
    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("node is not available")

    def test_polling_stops_when_background_update_fails(self):
        script = frontend_harness("""
            apiResponses.push({
              core_version: "v1",
              update: { core_action: { state: "failed", message: "download failed" } }
            });
            try {
              await waitForCoreUpdate("v1");
              throw new Error("polling did not reject");
            } catch (error) {
              if (error.message !== "download failed") throw error;
            }
        """)

        result = run_node(script)

        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_transfer_reasons_are_scoped_and_never_render_arbitrary_text(self):
        result = run_node(frontend_harness("""
            globalThis.webReleases = {};
            globalThis.webUpdate = {local:{phase:"failed", fallbacks:[
              {source:"CNB", reason:"invalid_package"}, {source:"GHProxy", reason:"http", http_status:429}]}};
            assert.match(updateProgressContent("web"), /上次 Web 换源原因.*CNB.*安装包.*GH-Proxy.*HTTP 429/);
            assert.doesNotMatch(updateProgressContent("web"), /<progress/);
            SETTINGS_STATE.updateState = {
              resource_action:{state:"completed",fallbacks:[{source:"GithubTree",reason:"timeout"}]},
              core_action:{state:"failed",fallbacks:[{source:"CNB",reason:"<img>",http_status:"PRIVATE"},
                {source:"<img>",reason:"timeout"},{source:"GHProxy",reason:"http",http_status:404}]}
            };
            assert.match(updateProgressContent("resource"), /校验信息获取失败.*超时.*跳过镜像/);
            const note = updateProgressContent("core");
            assert.match(note,/CNB.*不可用/);
            assert.doesNotMatch(note, /img|PRIVATE|404|跳过镜像/);
            SETTINGS_STATE.updateState = {};
            assert.equal(updateProgressContent("core"), "");
        """))
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_polling_survives_restart_and_finishes_on_new_version(self):
        script = frontend_harness("""
            apiResponses.push(new Error("service restarting"));
            apiResponses.push({ core_version: "v2", update: {} });
            await waitForCoreUpdate("v1");
            if (SETTINGS_STATE.updateStatus !== "核心已更新到 v2") {
              throw new Error("unexpected status: " + SETTINGS_STATE.updateStatus);
            }
            if (SETTINGS_STATE.updateStatusLevel !== "ok") {
              throw new Error("unexpected level: " + SETTINGS_STATE.updateStatusLevel);
            }
        """)

        result = run_node(script)

        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_resource_polling_refreshes_options_only_on_confirmed_success(self):
        result = run_node(frontend_harness("""
            const running = {job_id: "one", state: "running", ok: true};
            apiResponses.push(running, {resource_action: running},
              {resource_action:{...running, state:"completed", message:"done"}},
              {resource_version:"new", update:{}});
            await Promise.all([updateResourceNow(), updateResourceNow()]);
            assert.equal(SETTINGS_STATE.updateStatus, "done");
            assert.equal(SETTINGS_STATE.resourceVersion, "new");
            assert.equal(SETTINGS_STATE.updateBusy, "");
            assert.equal(refreshes.length, 1);
            assert.equal(paths.filter(p => p === "/api/update/resource").length, 1);
            assert.equal(paths.filter(p => p === "/api/update/state").length, 2);
            apiResponses.push(running, {resource_action:{...running, state:"failed", ok:false, message:"bad zip"}});
            await updateResourceNow();
            assert.equal(SETTINGS_STATE.updateStatusLevel, "err");
            assert.equal(SETTINGS_STATE.updateStatus, "bad zip");
            assert.equal(refreshes.length, 1);
            apiResponses.push(running, {resource_action:{...running,state:"failed",ok:false,stage:"reload",
              reason:"reload_failed",message:"private/path"}});
            await updateResourceNow();
            assert.equal(SETTINGS_STATE.updateStatusLevel, "err");
            assert.match(SETTINGS_STATE.updateStatus,/重载资源.*核心重载失败/);
            assert.doesNotMatch(SETTINGS_STATE.updateStatus,/private|资源已更新/);
            assert.equal(refreshes.length, 1);
            apiResponses.push({resource_action:{...running, job_id:"other", state:"completed"}});
            await followResourceUpdate(running);
            assert.equal(SETTINGS_STATE.updateStatusLevel, "err");
            assert.equal(refreshes.length, 1);
        """))
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_core_resume_advances_progress_from_version_without_post(self):
        result = run_node(frontend_harness("""
            const frames = [];
            document.querySelector = selector => selector.includes("data-update-progress") ?
              {set innerHTML(markup){frames.push(markup)}} : null;
            const snapshot = downloaded => ({core_version:"v6.23.5", update:{core_action:{state:"running",
              progress:{stage:"download", source:"Github", total:4096, downloaded}}}});
            apiResponses.push(snapshot(1024), snapshot(2048), {core_version:"v6.23.6", update:{}});
            await loadVersionInfo();
            await new Promise(resolve => setImmediate(resolve));
            assert.ok(frames.some(markup => markup.includes('value="50"')));
            assert.equal(SETTINGS_STATE.updateBusy, "");
            assert.equal(SETTINGS_STATE.updateStatusLevel, "ok");
            assert.ok(paths.every(p => p.startsWith("/api/version?")));
        """))
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_resource_polling_resumes_on_reload_without_a_second_post(self):
        result = run_node(frontend_harness("""
            const job = {job_id:"resume", state:"running", ok:true};
            apiResponses.push({update:{resource_action:job}},
              {resource_action:{...job, state:"completed", message:"finished"}}, {update:{}});
            await loadVersionInfo();
            await new Promise(resolve => setImmediate(resolve));
            assert.equal(SETTINGS_STATE.updateStatus, "finished");
            assert.equal(SETTINGS_STATE.updateBusy, "");
            assert.equal(refreshes.length, 1);
            assert.ok(!paths.includes("/api/update/resource"));
        """))
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_resource_terminal_state_survives_refresh_and_only_refreshes_options_once(self):
        result = run_node(frontend_harness("""
            const failed = {job_id:"old", state:"failed", ok:false, message:"bad zip"};
            const success = {job_id:"new", state:"completed", ok:true, message:"installed"};
            apiResponses.push({update:{resource_action:failed}}, {update:{resource_action:success}},
                              {update:{resource_action:success}});
            await loadVersionInfo();
            assert.equal(updateStatusText(), "bad zip");
            assert.equal(SETTINGS_STATE.updateStatusLevel, "err");
            await loadVersionInfo();
            await new Promise(resolve => setImmediate(resolve));
            assert.equal(updateStatusText(), "installed");
            await loadVersionInfo();
            assert.equal(refreshes.length, 1);
            assert.equal(paths.length, 3);
        """))
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)


def frontend_harness(body: str) -> str:
    harness = textwrap.dedent("""
        const fs = require("fs");
        const vm = require("vm");

        const apiResponses = [], paths = [], refreshes = [];
        const context = {
          console, paths, refreshes, setImmediate, assert: require("node:assert/strict"),
          document: { querySelector: () => null },
          renderSettingsView: () => {},
          loadOptions: async () => refreshes.push(true),
          SETTINGS_STATE: {
            coreVersion: "v1",
            maaVersion: "v1",
            updateStatus: "",
            updateStatusLevel: "",
            updateState: null,
          },
          api: async (path) => {
            paths.push(path);
            const value = apiResponses.shift();
            if (value instanceof Error) throw value;
            return value;
          },
          updateClientType: () => "Official",
          refreshUpdateStatusLine: () => {},
          setTimeout: (callback) => { callback(); return 1; },
          clearTimeout: () => {},
          encodeURIComponent,
          Promise,
          Error,
          process,
        };
        vm.createContext(context);
        const source = fs.readFileSync("web/views/settings/sections/update.js", "utf8");
        vm.runInContext(source, context);

        vm.runInContext(`
          (async () => {
            __BODY__
          })().catch((error) => {
            console.error(error.stack || error.message || String(error));
            process.exitCode = 1;
          });
        `, Object.assign(context, { apiResponses }));
    """)
    return harness.replace("__BODY__", textwrap.dedent(body))


def run_node(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["node", "-e", script],
        cwd=Path(__file__).resolve().parents[1],
        text=True,
        capture_output=True,
        timeout=30,
    )


if __name__ == "__main__":
    unittest.main()
