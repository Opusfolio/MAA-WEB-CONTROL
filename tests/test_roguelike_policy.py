import copy
import unittest

from app.manual_queue import ManualQueueError, prepare_manual
from app.roguelike_policy import ANIMALS, DIFFICULTY, INT_MAX, MODES, THEMES, compile_roguelike, describe_roguelike


class RoguePolicyTest(unittest.TestCase):
    def test_theme_and_strategy_grid(self):
        for theme, name in THEMES.items():
            choices = {0, 1, 4, 6, 7} | {'Sami': {5}, 'Sarkaz': {10001}, 'JieGarden': {20001}}.get(theme, set())
            if theme == 'BlackFlow':
                choices = {0, 1, 30001, 30003}
            for mode, strategy in MODES.items():
                with self.subTest(name=name, mode=mode):
                    raw = dict(theme=name, strategy=strategy+'，说明', difficulty=DIFFICULTY[theme])
                    if mode not in choices:
                        with self.assertRaises(ValueError):
                            compile_roguelike(raw)
                        continue
                    p = compile_roguelike(raw)
                    self.assertEqual((p['theme'], p['mode'], p['difficulty']), (theme, mode, DIFFICULTY[theme]))
                    self.assertIn(strategy, describe_roguelike(p, []))
                    with self.assertRaises(ValueError):
                        compile_roguelike(dict(raw, difficulty=DIFFICULTY[theme]+1))
        for client in ['YoStarJP', 'txwy', 'YoStarEN', 'YoStarKR']:
            with self.assertRaisesRegex(ValueError, '官服'):
                compile_roguelike({'theme':'BlackFlow'}, client=client)

    def test_bad_counts_are_not_loosened_and_private_keys_do_not_pass(self):
        self.assertEqual(compile_roguelike({'private':'secret'}), dict(theme='Phantom', mode=0, starts_count=1,
                                                                      difficulty=-1, investment_enabled=False))
        for key in ['starts_count', 'invest_count', 'investments_count', 'difficulty', 'mode']:
            for value in [True, [], -2, {}, '1.0', 0.5, ' +5', 'unknown', '', None, INT_MAX+1]:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    compile_roguelike({key:value})
        for key in ['enable', 'investment_enabled', 'stop_at_max_level', 'stop_when_deposit_full', 'use_nonfriend_support']:
            with self.assertRaises(ValueError):
                compile_roguelike({key:'false'})
        p = compile_roguelike(dict(investments_count='7', invest_count='invalid', mode='0', strategy='旧值',
                                   stop_at_max_level=False, stop_when_level_max=True, starts_count='0'))
        self.assertEqual((p['investments_count'], p['stop_at_max_level'], p['starts_count']), (7, False, 0))

    def test_no_stale_seed_input_or_private_preview(self):
        note = []
        raw = dict(theme='萨卡兹', start_with_seed='Secret01', core_char='NAME', use_support=True)
        self.assertNotIn('start_with_seed', compile_roguelike(raw, warn=note.append))
        self.assertIn('不输入种子', ''.join(note))
        p = compile_roguelike(dict(raw, squad='后勤分队', mode=1, investment_enabled=True, investments_count=15))
        self.assertEqual(p['start_with_seed'], 'Secret01')
        info = describe_roguelike(p, note)
        self.assertIn('15 次', info)
        self.assertIn('助战 1 位', info)
        self.assertNotIn('NAME', info)
        self.assertNotIn('Secret01', info + str(note))
        for value in ['echo secret', 'A\nB', 'false', 12, 'abc;def', 'A'*65]:
            with self.assertRaises(ValueError):
                compile_roguelike(dict(raw, start_with_seed=value, mode=1, squad='点刺成锭分队'))

    def test_clear_overrides_legacy_and_dormant_fields(self):
        old = dict(mode=0, theme='萨卡兹', core_char='NAME', use_support=True, core_char_list=[],
                   start_with_elite_two=True, monthly_squad_check_comms=True, blackflow_start_rewards=71,
                   collectible_mode_shopping=True, use_foldartal=True, start_foldartal_list=['test'])
        p = compile_roguelike(old)
        self.assertEqual(set(p)&set(old), {'theme', 'mode', 'core_char_list'})
        self.assertNotIn('core_char_list', compile_roguelike(dict(old, mode=6)))
        with self.assertRaisesRegex(ValueError, '助战'):
            compile_roguelike(dict(mode=4, core_char='NAME', use_support=True, start_with_elite_two=True))
        with self.assertRaisesRegex(ValueError, '范式'):
            compile_roguelike(dict(theme='萨米', mode=5, check_collapsal_paradigms=False))

    def test_serpent_only_rewards_cannot_become_accept_any(self):
        base = dict(theme='BlackFlow', mode=30003, difficulty=6, blackflow_start_utopia=True,
                    blackflow_start_reward_priority=['pegasus'], blackflow_start_rewards=64)
        with self.assertRaisesRegex(ValueError, '羽蛇'):
            compile_roguelike(base)
        for mask in range(4096):
            p = compile_roguelike(dict(base, blackflow_start_animals=[ANIMALS[-1]], blackflow_start_rewards=mask))
            self.assertEqual(p['blackflow_start_rewards'], mask)
        note = []
        mixed = compile_roguelike(dict(base, blackflow_start_rewards=65))
        self.assertIn('奖励 1 项', describe_roguelike(mixed, note))
        self.assertIn('忽略羽蛇', ''.join(note))
        self.assertIn('命中任一项（未编号物）', describe_roguelike(mixed, []))
        self.assertIn('按顺序选卡（襁褓天马）', describe_roguelike(mixed, []))
        full = compile_roguelike(dict(base, blackflow_start_animals=[ANIMALS[-1]],
                                      blackflow_start_rewards=2049,
                                      blackflow_start_reward_priority=['space_lease', 'pegasus']))
        detail = describe_roguelike(full, [])
        self.assertIn('命中任一项（未编号物、襁褓金乌）', detail)
        self.assertIn('按顺序选卡（空间租赁 → 襁褓天马）', detail)
        off = compile_roguelike(dict(base, blackflow_start_utopia=False, blackflow_start_rewards=0))
        self.assertNotIn('选卡', describe_roguelike(off, []))
        for priority in [[], [1], ['pegasus']*2, ['unknown']]:
            with self.assertRaisesRegex(ValueError, '优先级'):
                compile_roguelike(dict(base, blackflow_start_reward_priority=priority, blackflow_start_rewards=0))

    def test_blackflow_preview_preserves_repeated_targets_and_profile_requirement(self):
        for target, label in zip(ANIMALS, ("襁褓猫", "襁褓犬", "襁褓三头犬", "襁褓羽蛇")):
            p = compile_roguelike(dict(theme="BlackFlow", mode=30001, blackflow_cultivation_target=target))
            self.assertEqual(p["blackflow_strategy"], "baby_animal")
            text = describe_roguelike(p, [])
            self.assertIn("培育目标 " + label, text)
            self.assertEqual("第三层培育" in text, target in ("swaddled_cerberus", "swaddled_feathered_serpent"))
        p = compile_roguelike(dict(theme="BlackFlow", mode=30003, blackflow_start_animals=["swaddled_cat"] * 2))
        self.assertIn("准备局动物 2 只（襁褓猫、襁褓猫）", describe_roguelike(p, []))
        p = compile_roguelike(dict(theme="BlackFlow", mode=30003))
        self.assertIn("准备局不指定动物", describe_roguelike(p, []))

    def test_only_this_run_can_cap_or_turn_off_not_enable_investment(self):
        params = dict(theme='BlackFlow', mode=0, investment_enabled=True, invest_count='7',
                      blackflow_strategy='burn_with_investment', starts_count=999999)
        before = copy.deepcopy(params)
        source = dict(name='daily', tasks=[dict(id='r', type='Roguelike', enabled=True, params=params)])

        def edited(**change):
            data, _ = prepare_manual(source, source, 'all', None, [dict(id='r', **change)])
            return compile_roguelike(data['tasks'][0]['params'])

        self.assertEqual(edited(starts_count=2)['starts_count'], 2)
        self.assertEqual(edited(investments_count=4)['investments_count'], 4)
        self.assertEqual(edited(skip_investment=True)['blackflow_strategy'], 'burn')
        self.assertFalse(edited(skip_investment=True)['investment_enabled'])
        for row in [dict(starts_count=0), dict(starts_count=10000), dict(investments_count=8), dict(investments_count=0),
                    dict(skip_investment=False), dict(skip_investment=True, investments_count=1), dict(investment_enabled=True)]:
            with self.assertRaises(ManualQueueError):
                edited(**row)
        self.assertEqual(params, before)
        params['investment_enabled'] = False
        with self.assertRaises(ManualQueueError):
            edited(investments_count=3)
