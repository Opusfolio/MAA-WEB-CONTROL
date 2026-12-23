import shutil
import subprocess
import unittest
from pathlib import Path


def stronghold(**params):
    from app.models import ToolRequest
    from app.tool_tasks import tool_append_call

    return tool_append_call(ToolRequest(tool="stronghold_protocol", params=params))


class StrongholdProtocolTest(unittest.TestCase):
    def test_badge_defaults_and_colored_goal(self):
        call = stronghold()
        self.assertEqual(call.type, "StrongholdProtocol")
        self.assertEqual(call.task_id, "tool-stronghold_protocol")
        self.assertEqual(call.params, {
            "mode": "badge", "theme": "Regulation", "target": 3, "runs": 60, "attempts": 0,
        })
        # The attempt cap can stop a run before the win goal is reached.
        params = {"mode": "badge", "theme": "Regulation", "target": 6, "runs": 9, "attempts": 2}
        self.assertEqual(stronghold(**params).params, params)

    def test_score_has_no_badge_or_custom_fields(self):
        call = stronghold(mode="score")
        self.assertEqual(call.type, "StrongholdProtocol")
        self.assertEqual(call.params, {"mode": "score"})

    def test_rejects_unknown_or_inapplicable_fields(self):
        for params in ({"season": "Regulation"}, {"task_names": ["MiniGame@SPA@Begin"]},
                       {"params": {}}, {"score": 10}, {"mode": "score", "theme": "Regulation"},
                       {"mode": "score", "target": 3}, {"mode": "score", "runs": 1},
                       {"mode": "score", "attempts": 0}):
            with self.subTest(params=params), self.assertRaises(ValueError):
                stronghold(**params)

    def test_rejects_closed_season_wrong_types_and_integer_overflow(self):
        invalid = {
            "mode": [None, True, [], "", "Badge"],
            "theme": [None, "Alliance", "regulation", "规程"],
            "target": [None, True, 3.0, "6", 4],
            "runs": [None, True, 1.0, "1", 0, -1, 2**31],
            "attempts": [None, False, 0.0, "0", -1, 2**31],
        }
        for key, values in invalid.items():
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    stronghold(**{key: value})


class StrongholdFrontendTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node is not available")
    def test_mini_game_dispatches_the_dedicated_task_in_both_modes(self):
        script = r"""
        const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
        const context = vm.createContext({
          assert, window: {}, document: {getElementById: () => null},
          localStorage: {getItem: key => key === 'maa-web.toolsState' ? '{"tab":5,"miniGame":"MiniGame@SPA"}' : null},
          activeClientOptions: () => ({tools: {mini_games: [{value:'MiniGame@SPA@Begin'}]}}),
        });
        for (const file of ['core/storage', 'core/state', 'views/tools/index', 'views/tools/modern']) {
          vm.runInContext(fs.readFileSync('web/' + file + '.js', 'utf8'), context, {filename:file});
        }
        vm.runInContext(`
          state.profile = {name: 'daily'};
          const requests = [], errors = [];
          function api(path, {method, body}) {
            assert.equal(method, 'POST');
            requests.push({path, body: body && JSON.parse(body)});
            return Promise.resolve({ok: true});
          }
          function showError(err) { errors.push(err.message); }
          function showNotice() {}
          const set = (key, value) => onToolsChange({target: {dataset:{strongholdField:key}, value}});
          assert.match(renderToolTab(), /卫戍协议：规程/);
          assert.match(renderToolTab(), /金色/);
          assert.match(renderToolTab(), /彩色/);
          assert.ok(!availableMiniGames().some(item => item.value.startsWith('MiniGame@SPA')));
          set('target', '6'); set('runs', '7'); set('attempts', '2');
          runToolsAction('startMini');
          assert.deepEqual(requests.shift(), {path:'/api/tools/run', body:{
            tool:'stronghold_protocol', profile_name:'daily',
            params:{mode:'badge', theme:'Regulation', target:6, runs:7, attempts:2}
          }});
          runToolsAction('startMini');
          assert.equal(requests.shift().path, '/api/tools/stop');
          for (const bad of ['', '-1', '2.5', '2147483648']) {
            set('attempts', bad);
            runToolsAction('startMini');
            assert.equal(TOOLS_STATE.miniRunning, false);
            assert.match(errors.shift(), /尝试上限/);
          }
          assert.equal(requests.length, 0);
          set('mode', 'score');
          assert.doesNotMatch(renderToolTab(), /data-stronghold-field="(target|runs|attempts)"/);
          runToolsAction('startMini');
          assert.deepEqual(requests.shift(), {path:'/api/tools/run', body:{
            tool:'stronghold_protocol', profile_name:'daily', params:{mode:'score'}
          }});
          onToolsChainEvent('maa.task_chain.completed', Date.now());
          TOOLS_STATE.miniGame = 'MiniGame@SecretFront';
          runToolsAction('startMini');
          assert.deepEqual(requests.shift().body.params, {task_names:['MiniGame@SecretFront@Begin@EndingA']});
        `, context);
        """
        result = subprocess.run(["node", "-e", script], cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
