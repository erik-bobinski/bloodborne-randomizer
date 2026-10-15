import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from unittest.mock import patch
from types import SimpleNamespace

from tools.bb_enemizer.chalice_source_profiles import (
    ALTERNATE_MAP, ALTERNATE_PATH, INITIALIZATION, PROFILES,
    adapt_chalice_sources, source_map_candidates,
)


class ChaliceSourceProfileTests(unittest.TestCase):
    def test_ap_and_standalone_dispatch_one_engine_with_same_native_resources(self):
        from tools import build_boss_encounters, player_boss_builder, standalone_boss_builder

        arguments = ['--pool', 'custom', '--bosses', 'undead-giant', '--seed', 'shared']
        with patch.object(build_boss_encounters, 'main', return_value=0) as engine:
            self.assertEqual(0, player_boss_builder.main(arguments + ['--event-overrides', 'ap-events']))
            ap = engine.call_args.args[0]
            self.assertEqual(0, standalone_boss_builder.main(arguments))
            standalone = engine.call_args.args[0]
            for command in (ap, standalone):
                routes = command.index('--native-routes')
                plans = command.index('--native-plans')
                self.assertEqual([str(path) for path in player_boss_builder.NATIVE_ROUTES],
                                 command[routes + 1:plans])
                self.assertEqual(str(player_boss_builder.NATIVE_PLANS), command[plans + 1])
            self.assertEqual('ap-events', ap[ap.index('--event-overrides') + 1])
            self.assertNotIn('--event-overrides', standalone)
            with self.assertRaises(SystemExit):
                standalone_boss_builder.main(arguments + ['--event-overrides', 'ap-events'])
            self.assertEqual(2, engine.call_count)

    def test_frontends_reexport_the_shared_requirements_and_serials(self):
        from tools.bb_enemizer import boss_sources
        from tools import build_standalone_randomizer
        from tools.bb_standalone_app import install

        self.assertIs(boss_sources.chalice_requirements, build_standalone_randomizer.chalice_requirements)
        self.assertIs(boss_sources.CHALICE_DONOR_SERIALS, install.CHALICE_DONOR_SERIALS)
        self.assertEqual({'CUSA03173', 'CUSA00900'}, boss_sources.CHALICE_DONOR_SERIALS)

    def test_shared_resolver_keeps_canonical_first_and_deduplicates_alternates(self):
        from tools.bb_enemizer import boss_sources

        first = 'm29_01_13_00/m29_01_13_08.msb.dcx'
        second = 'm29_01_13_00/m29_01_13_09.msb.dcx'
        requirements = (['m29.emevd.dcx'], [first, second])
        with patch.object(boss_sources, 'chalice_requirements', return_value=requirements):
            find = Mock(side_effect=lambda relative: Path(relative) if relative == first else None)
            sources, missing = boss_sources.resolve_chalice_maps(find)
            self.assertEqual({first: Path(first)}, sources)
            self.assertEqual([second], missing)
            self.assertEqual([first, second, ALTERNATE_PATH], [call.args[0] for call in find.call_args_list])
            find = Mock(side_effect=lambda relative: Path(relative) if relative == ALTERNATE_PATH else None)
            sources, missing = boss_sources.resolve_chalice_maps(find)
            self.assertEqual({ALTERNATE_PATH: Path(ALTERNATE_PATH)}, sources)
            self.assertEqual(0, len(missing))

    def test_native_route_build_skips_nested_constructor_gate_and_legacy_keeps_it(self):
        from tools import build_boss_encounters as builder

        args = SimpleNamespace(arena='amygdala', donor='undead-giant', pool=None,
                               events=Path('events'), output=Path('output'), maps=Path('maps'),
                               scripts=Path('scripts'), gameparam=Path('gameparam'),
                               paramdef=Path('paramdef'), bundle=Path('bundle'), writer=Path('writer'))
        class ReachedInputValidation(Exception):
            pass
        for native in (False, True):
            with self.subTest(native=native):
                args.native_routes = [Path('reviewed-routes.json')] if native else None
                with patch.object(builder, 'reusable_recipes', return_value={}), \
                        patch.object(builder, 'chalice_recipes', return_value={('amygdala', 'undead-giant'): object()}), \
                        patch.object(builder, 'validate_original_source') as validate, \
                        patch.object(builder, 'check_output', side_effect=ReachedInputValidation):
                    with self.assertRaises(ReachedInputValidation):
                        builder._build_once(args)
                    self.assertEqual(0 if native else 2, validate.call_count)

    def setup_case(self, original='m29_01_13_08'):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        maps = Path(temporary.name)
        alternate = maps / ALTERNATE_PATH
        alternate.parent.mkdir()
        alternate.touch()
        profile = PROFILES[original]
        row = {'source_map': original, 'source_part': profile['part'],
               'source_entity_id': profile['original_entity'],
               'source_archetype': copy.deepcopy(profile['archetype']),
               'source_initialization': copy.deepcopy(INITIALIZATION),
               'source_provenance': {'format': 'bb-boss-actor-pin-v1',
                                     'part_sha256': profile['original_pin']}}
        plan = {'boss_contract': {'source_map': original,
                                 'source_constructor_sha256': 'original-constructor-pin',
                                 'chalice_source_constructor': {'event_file': 'original'}},
                'boss_actor_initializations': [copy.deepcopy(row)],
                'primary_init_source_bindings': [copy.deepcopy(row)],
                'boss_character_ffx_requirements': [dict(row, source_anibnd_sha256='animation-pin')],
                'boss_character_ffx_bank_requirements': [dict(row, roots=['effect-witness'])]}
        part = {'name': profile['part'], 'kind': 'enemy', 'entity_id': profile['entity'],
                'fingerprint': profile['pin'], 'source_archetype': copy.deepcopy(profile['archetype']),
                'source_initialization': copy.deepcopy(INITIALIZATION)}
        inspect = Mock(return_value={'map': ALTERNATE_MAP, 'map_sha256': 'actual-map-pin', 'parts': [part]})
        return maps, plan, inspect

    def test_candidates_preserve_canonical_path_and_name_real_alternate(self):
        self.assertEqual(('m29_01_13_00/m29_01_13_08.msb.dcx', ALTERNATE_PATH),
                         source_map_candidates('m29_01_13_00/m29_01_13_08.msb.dcx'))
        self.assertEqual(('m29_01_13_00/m29_01_13_09.msb.dcx', ALTERNATE_PATH),
                         source_map_candidates('m29_01_13_00/m29_01_13_09.msb.dcx'))
        self.assertEqual(('other.msb.dcx',), source_map_candidates('other.msb.dcx'))

    def test_original_map_keeps_original_pins(self):
        maps, plan, inspect = self.setup_case()
        (maps / 'm29_01_13_08.msb.dcx').touch()
        before = copy.deepcopy(plan)
        adapt_chalice_sources([plan], maps, inspect)
        self.assertEqual(before, plan)
        inspect.assert_not_called()

    def test_both_alternatives_rebind_all_actor_proofs_and_keep_effect_witnesses(self):
        for original in PROFILES:
            with self.subTest(original=original):
                maps, plan, inspect = self.setup_case(original)
                adapt_chalice_sources([plan], maps, inspect)
                for field in ('boss_actor_initializations', 'primary_init_source_bindings',
                              'boss_character_ffx_requirements', 'boss_character_ffx_bank_requirements'):
                    row = plan[field][0]
                    self.assertEqual(ALTERNATE_MAP, row['source_map'])
                    self.assertEqual(PROFILES[original]['entity'], row['source_entity_id'])
                    self.assertEqual(PROFILES[original]['pin'], row['source_provenance']['part_sha256'])
                self.assertEqual('animation-pin', plan['boss_character_ffx_requirements'][0]['source_anibnd_sha256'])
                self.assertEqual(['effect-witness'], plan['boss_character_ffx_bank_requirements'][0]['roots'])
                self.assertEqual(original, plan['boss_contract']['source_profile']['original_source_map'])
                self.assertNotIn('chalice_source_constructor', plan['boss_contract'])
                self.assertNotIn('source_constructor_sha256', plan['boss_contract'])

    def test_alternate_actor_drift_and_ambiguity_refuse(self):
        for field in ('name', 'kind', 'entity_id', 'fingerprint', 'source_archetype', 'source_initialization', 'duplicate'):
            with self.subTest(field=field):
                maps, plan, inspect = self.setup_case()
                part = inspect.return_value['parts'][0]
                if field == 'duplicate':
                    inspect.return_value['parts'].append(copy.deepcopy(part))
                else:
                    part[field] = None
                with self.assertRaisesRegex(ValueError, 'provenance drift'):
                    adapt_chalice_sources([plan], maps, inspect)

    def test_missing_alternate_and_unreviewed_original_plan_refuse(self):
        maps, plan, inspect = self.setup_case()
        (maps / ALTERNATE_PATH).unlink()
        with self.assertRaisesRegex(ValueError, 'missing reviewed alternate'):
            adapt_chalice_sources([plan], maps, inspect)
        (maps / ALTERNATE_PATH).touch()
        plan['boss_actor_initializations'][0]['source_provenance']['part_sha256'] = 'arbitrary'
        with self.assertRaisesRegex(ValueError, 'reviewed original actor'):
            adapt_chalice_sources([plan], maps, inspect)
        maps, plan, inspect = self.setup_case()
        plan['primary_init_source_bindings'][0]['source_initialization']['talk_id'] = 42
        with self.assertRaisesRegex(ValueError, 'reviewed original actor'):
            adapt_chalice_sources([plan], maps, inspect)


if __name__ == '__main__':
    unittest.main()
