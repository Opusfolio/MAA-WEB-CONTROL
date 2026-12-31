"""Exercise the diagnostic and save paths with a simulated WebGPU adapter."""
from pathlib import Path
import subprocess
import unittest


SETTINGS = Path(__file__).resolve().parents[1] / "web/views/settings/sections"
BOOT = r"""
const assert = require("node:assert/strict");
const SETTINGS_STATE = {clientType:"Official",inference:{backend:"webgpu",device:3}};
let allow=false, locked=false, ask=[], writes=[], renderCount=0, errors=[];
let window={confirm(text){ ask.push(text);return allow; }};
function renderSettingsView(){renderCount++;}
function isSettingsEditingLocked(){return locked;}
function showError(error){errors.push(error.message);}
function showToast(message){errors.push(message);}
let read=async config=>({config,ok:false,accurate:true,fallback:true});
let write=async ()=>{};
async function api(path,options){
  if(options.method==="PUT"){
    assert.equal(path,"/api/inference");
    writes.push(JSON.parse(options.body));
    return write();
  }
  return read(options.body && JSON.parse(options.body));
}
const probe=()=>runInferenceProbe("checkOcr");
"""


class InferenceUiTest(unittest.TestCase):
    def js(self, body):
        code = BOOT + (SETTINGS / "performance.js").read_text(encoding="utf-8")
        code += "\n(async()=>{" + body + "})().catch(e=>{console.error(e);process.exitCode=1});"
        result = subprocess.run(["node", "-"], input=code, text=True, encoding="utf-8",
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_copy_fallback_retries_without_writing_and_ignores_superseded_reports(self):
        self.js("""
        const area={value:"",select(){this.selected=true;}};
        const manual={hidden:true,querySelector:()=>area};
        globalThis.document={querySelector:()=>manual,activeElement:{dataset:{settingsAction:"copyOcr"}}};
        let calls=0, finish;
        globalThis.copyTextToClipboard=async()=>{calls++;throw Error("sensitive")};
        await probe();
        await runInferenceProbe("copyOcr");
        assert.equal(area.selected,true);
        assert.equal(manual.hidden,false);
        assert.deepEqual(JSON.parse(area.value),ocrProbe.report);
        assert.doesNotMatch(errors.join(),/sensitive/);
        copyTextToClipboard=async text=>text===area.value;
        await runInferenceProbe("copyOcr");
        assert.equal(manual.hidden,true);
        assert.equal(area.value,"");
        copyTextToClipboard=()=>new Promise(resolve=>{calls++;finish=resolve});
        const pending=runInferenceProbe("copyOcr");
        await runInferenceProbe("copyOcr");
        assert.equal(calls,2);
        const count=errors.length;
        await probe();
        finish(false);
        await pending;
        assert.equal(errors.length,count);
        assert.equal(manual.hidden,true);
        const late=runInferenceProbe("copyOcr");
        SETTINGS_STATE.inference.device=2;
        finish(false);
        await late;
        assert.equal(errors.length,count);
        assert.equal(writes.length,0);
        """)

    def test_legacy_clipboard_failure_removes_temporary_textarea(self):
        code = (SETTINGS.parents[2] / "shared/toast.js").read_text(encoding="utf-8")
        self.js("""
        let removed=0;
        const document={createElement:()=>({style:{},setAttribute(){},select(){},remove(){removed++}}),
          body:{appendChild(){}},execCommand(){throw Error("disabled")}};
        """ + code + """
        assert.equal(legacyCopy("report"),false);
        assert.equal(removed,1);
        document.execCommand=()=>true;
        assert.equal(legacyCopy("report"),true);
        assert.equal(removed,2);
        """)

    def test_review_is_scoped_to_client_backend_index_and_cancel_is_read_only(self):
        self.js("""
        await probe();
        await saveInferenceConfig();
        assert.equal(writes.length,0);
        assert.match(ask[0],/WebGPU #3.*回退 CPU/);
        SETTINGS_STATE.clientType="YoStarJP";
        assert.equal(gpuTrialWarning(),"");
        read=async config=>({config,ok:true,accurate:true,fallback:false});
        await probe();
        SETTINGS_STATE.clientType="Official";
        SETTINGS_STATE.inference.backend="auto";
        assert.equal(gpuTrialWarning(),"");
        read=async config=>({config,ok:false,accurate:false,fallback:false});
        await probe();
        assert.match(gpuTrialWarning(),/GPU 自动选择 #3.*未通过/);
        SETTINGS_STATE.inference.backend="webgpu";
        SETTINGS_STATE.inference.device=1;
        assert.equal(gpuTrialWarning(),"");
        SETTINGS_STATE.inference.device=3;
        assert.match(gpuTrialWarning(),/回退 CPU/);
        allow=true;
        await saveInferenceConfig();
        assert.equal(ask.length,2);
        assert.deepEqual(writes,[{backend:"webgpu",device:3}]);
        """)

    def test_transport_failure_and_late_results_cannot_silence_a_warning(self):
        self.js("""
        await probe();
        read=async ()=>{throw Error("offline")};
        await probe();
        await runInferenceProbe("detectDevices");
        assert.match(gpuTrialWarning(),/回退 CPU/);
        let finish;
        read=config=>new Promise(resolve=>finish=()=>resolve({config,ok:true,accurate:true}));
        const pending=probe();
        await saveInferenceConfig();
        assert.equal(ask.length+writes.length,0);
        SETTINGS_STATE.inference.device=4;
        finish();
        await pending;
        assert.equal(ocrProbe.report,null);
        SETTINGS_STATE.inference.device=3;
        assert.match(gpuTrialWarning(),/回退 CPU/);
        read=async config=>({config,ok:true,accurate:true});
        await probe();
        assert.equal(gpuTrialWarning(),"");
        await saveInferenceConfig();
        assert.equal(writes.length,1);
        assert.equal(ask.length,0);
        """)

    def test_confirm_rechecks_selection_and_save_keeps_newer_draft(self):
        self.js("""
        await probe();
        window.confirm=()=>{SETTINGS_STATE.inference.device=4;return true;};
        await saveInferenceConfig();
        assert.equal(writes.length,0);
        locked=true;
        await saveInferenceConfig();
        assert.equal(writes.length,0);
        locked=false;
        let finish;
        write=()=>new Promise(resolve=>finish=resolve);
        const saving=saveInferenceConfig();
        SETTINGS_STATE.inference.device=5;
        await saveInferenceConfig();
        finish();
        await saving;
        assert.deepEqual(writes,[{backend:"webgpu",device:4}]);
        assert.equal(SETTINGS_STATE.inference.device,5);
        assert.match(SETTINGS_STATE.inferenceStatus,/尚未保存/);
        assert.equal(ocrProbe.saving,false);
        """)
