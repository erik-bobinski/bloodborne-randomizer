"""Experimental modes must compose, survive cache reuse, and roll back cleanly."""
import json
from dataclasses import replace
import unittest
from pathlib import Path
from unittest.mock import patch

from bb_launcher.core import BOSS_EVENT_PATH, SUPPRESSION_PATH, SeedCache, ValidationError, sha256_file
from bb_launcher.workflow import (
    EnemizerBuild, EnemizerOptions, EnemizerToolchain, LauncherWorkflow,
    chalice_map_sources, encounter_character_sources, encounter_event_sources,
    encounter_sfx_sources,
)
from test_launcher_core import write_boss_encounter_overlay
import test_launcher_ui as fixtures
from tools.bb_enemizer.chalice_recipes import chalice_recipes, source_manifest


class ExperimentalToolchain(fixtures.FakeToolchain):
    def build_experimental(self, *, options, install, input_binder, **values):
        planned = self.build(**values)
        root = values['output_root'] / 'experimental-overlay'
        maps = root / 'dvdroot_ps4/map/MapStudio'
        maps.mkdir(parents=True)
        for source in planned.map_studio.iterdir():
            (maps / source.name).write_bytes(source.read_bytes())
        binder = root / SUPPRESSION_PATH
        binder.parent.mkdir(parents=True)
        binder.write_bytes(input_binder.read_bytes() + b'-normalized')
        scripts = root / 'dvdroot_ps4/script'
        scripts.mkdir()
        ai_file = scripts / 'm24_01_00_00.luabnd.dcx'
        ai_file.write_bytes(b'experimental-ai')
        plan = dict(planned.manifest)
        plan['scaling'] = {'enabled': True, 'applied': True}
        path = root / 'bb-enemizer-plan.json'
        path.write_text(json.dumps(plan))
        def save(name, value):
            (root / name).write_text(json.dumps(value))
        save('scaling-report.json', {'applied': True, 'output_plan_sha256': sha256_file(path),
             'output_gameparam_sha256': sha256_file(binder)})
        save('dvdroot_ps4/script.json', {'applied': True, 'plan_sha256': sha256_file(path),
             'maps': [{'map': ai_file.name, 'output_sha256': sha256_file(ai_file), 'missing_goals_after': 0}]})
        if options.boss_canary:
            event = root / BOSS_EVENT_PATH
            event.parent.mkdir()
            event.write_bytes(b'bsb-encounter')
            files = [p for p in root.rglob('*') if p.is_file()]
            save('boss-adapter-report.json', {'adapter': 'bsb-at-cleric-v1', 'applied': True,
                 'completion_event': 12411700, 'output_event_sha256': sha256_file(event),
                 'files': [{'path': p.relative_to(root).as_posix(), 'sha256': sha256_file(p)} for p in files]})
        return EnemizerBuild(maps, plan, sha256_file(path), path, root)


class ReviewedBossToolchain(fixtures.FakeToolchain):
    """A native-builder boundary fixture: core still verifies its real receipt."""
    def __init__(self, tools: Path):
        super().__init__()
        self.tools = tools
        self.tools.mkdir()
        (self.tools / 'BBBossEncounterBuilder.exe').write_bytes(b'boss-builder')
        (self.tools / 'BBEnemizerWriter.exe').write_bytes(b'boss-writer')
        (self.tools / 'BBEnemizerPlanner.exe').write_bytes(b'boss-planner')
        (self.tools / 'BBEventWriter.exe').write_bytes(b'boss-event-writer')
        self.native_patches = ('native_routes_base.json', 'native_routes_update.json',
                               'native_plan_templates.json')
        for name in self.native_patches:
            (self.tools / name).write_text('{"fixture": "authored patch identity"}', encoding='utf-8')

    @property
    def boss_encounter_builder_executable(self):
        return self.tools / 'BBBossEncounterBuilder.exe'

    @property
    def writer_executable(self):
        return self.tools / 'BBEnemizerWriter.exe'

    def boss_encounter_identity_inputs(self, inventory):
        if inventory is None:
            raise AssertionError('reviewed fixture expects its explicit inventory')
        return {
            'launcher-tools/boss-builder.exe': self.boss_encounter_builder_executable,
            'launcher-tools/boss-writer.exe': self.writer_executable,
            'launcher-tools/boss-planner.exe': self.tools / 'BBEnemizerPlanner.exe',
            'launcher-tools/boss-event-writer.exe': self.tools / 'BBEventWriter.exe',
            'launcher-input/enemy-inventory.tsv': inventory,
            **{'launcher-tools/' + name: self.tools / name for name in self.native_patches},
        }

    def build_boss_encounters(self, *, input_binder, **values):
        self.calls.append(values)
        overlay = write_boss_encounter_overlay(
            values['output_root'], source_binder=input_binder, seed=values['seed'],
            cathedral_input=b'verified-cathedral-overlay',
            scaled=values['options'].normalize_scaling,
        )
        plan = json.loads((overlay / 'bb-enemizer-plan.json').read_text())
        return EnemizerBuild(
            overlay / 'dvdroot_ps4/map/MapStudio', plan,
            sha256_file(overlay / 'bb-enemizer-plan.json'),
            overlay / 'bb-enemizer-plan.json', overlay,
        )


class ExperimentalLauncherTests(unittest.TestCase):
    def test_native_catalog_identity_uses_the_builders_packaged_copy(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            toolchain = EnemizerToolchain(root, app_root=root)
            inventory = root / 'inventory.tsv'
            names = ('native_routes_base.json', 'native_routes_update.json', 'native_plan_templates.json')
            packaged = toolchain.boss_encounter_builder_executable.parent / '_internal/tools/bb_enemizer'
            resources = [base / name for base in (packaged, root / 'tools/bb_enemizer') for name in names]
            for path in (toolchain.boss_encounter_builder_executable, toolchain.writer_executable,
                         toolchain.planner_executable, toolchain.event_writer_executable,
                         inventory, *resources):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'fixture')
            paths = toolchain.boss_encounter_identity_inputs(inventory)
            self.assertNotIn('launcher-tools/boss-inputs.db', paths)
            for name in names:
                catalogue = packaged / name
                key = 'launcher-tools/' + name
                self.assertEqual(catalogue, paths[key])
                before = sha256_file(paths[key])
                catalogue.write_bytes(b'updated native patch')
                self.assertNotEqual(before, sha256_file(paths[key]))

    def setUp(self):
        self.fixture = fixtures.LauncherUiWorkflowTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        event = self.fixture.install.patch / BOSS_EVENT_PATH
        event.write_bytes(b'original-cleric')
        self.tools = ExperimentalToolchain()
        self.workflow = LauncherWorkflow(self.fixture.repo, toolchain=self.tools,
                                         process_launcher=lambda _: [fixtures.Process(10), fixtures.Process(11)])

    def launch(self, **options):
        return self.workflow.randomize_and_launch(self.fixture.settings(), EnemizerOptions(**options),
                                                  process_is_running=lambda: False)

    def seed_good_pool_inputs(self):
        install = self.fixture.install
        donors = {donor for _arena, donor in chalice_recipes()}
        self.assertEqual(9, len(donors))
        for donor in donors:
            source = source_manifest(donor)
            event = Path('dvdroot_ps4/event') / source['event_file']
            map_name = source['source_map']
            map_path = Path('dvdroot_ps4/map/MapStudio') / f'{map_name[:-2]}00' / f'{map_name}.msb.dcx'
            for relative in (event, map_path):
                target = install.base / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(f'base {donor} {relative.name}'.encode())
        for relative, content in (
            ('dvdroot_ps4/event/m29.emevd.dcx', b'base chalice constructor'),
            ('dvdroot_ps4/chr/c5010.anibnd.dcx', b'base watchdog character'),
            ('dvdroot_ps4/sfx/frpg_sfxbnd_m29a.ffxbnd.dcx', b'base chalice effects'),
        ):
            target = install.base / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        return donors

    def test_switching_boss_scaling_and_normal_modes_changes_cache_and_restores_event(self):
        boss = self.launch(boss_canary=True)
        self.assertEqual(b'bsb-encounter', (self.fixture.install.mods / BOSS_EVENT_PATH).read_bytes())
        self.assertTrue((self.fixture.install.mods / SUPPRESSION_PATH).read_bytes().endswith(b'-normalized'))
        reused = self.launch(boss_canary=True)
        self.assertEqual(boss.cache_key, reused.cache_key)
        self.assertTrue(reused.reused)
        scaled = self.launch(normalize_scaling=True)
        self.assertFalse((self.fixture.install.mods / BOSS_EVENT_PATH).exists())
        normal = self.launch()
        self.assertFalse((self.fixture.install.mods / SUPPRESSION_PATH).read_bytes().endswith(b'-normalized'))
        self.assertEqual(3, len({boss.cache_key, scaled.cache_key, normal.cache_key}))
        self.assertEqual(b'original-cleric', (self.fixture.install.patch / BOSS_EVENT_PATH).read_bytes())

    def test_cache_rejects_missing_boss_receipt_and_mixed_scaling_plan(self):
        result = self.launch(boss_canary=True)
        path = result.build_path / 'seed-manifest.json'
        original = json.loads(path.read_text())
        modified = json.loads(path.read_text())
        modified['enemizer']['boss'] = None
        path.write_text(json.dumps(modified))
        with self.assertRaisesRegex(ValidationError, 'boss option, event and receipt'):
            SeedCache(result.build_path.parent).verify(result.build_path)
        original['enemizer']['scaling']['output_plan_sha256'] = '0' * 64
        path.write_text(json.dumps(original))
        with self.assertRaisesRegex(ValidationError, 'normalization receipt mismatch'):
            SeedCache(result.build_path.parent).verify(result.build_path)

    def test_reviewed_pool_uses_one_native_overlay_and_keeps_unaffected_ap_events(self):
        compiler = self.fixture.root / 'DarkScript3.exe'
        compiler.write_bytes(b'pinned compiler')
        tools = ReviewedBossToolchain(self.fixture.root / 'reviewed-tools')
        workflow = LauncherWorkflow(
            self.fixture.repo, toolchain=tools,
            process_launcher=lambda _: [fixtures.Process(10), fixtures.Process(11)],
        )
        from unittest.mock import patch
        with patch('bb_launcher.boss_compiler.ensure_boss_compiler', side_effect=AssertionError('runtime must not download DarkScript')):
            result = workflow.randomize_and_launch(
                self.fixture.settings(), EnemizerOptions(boss_pool='reviewed'),
                process_is_running=lambda: False,
            )
        identity = result.build_path.joinpath('seed-manifest.json').read_text()
        self.assertIn('"boss_encounters": true', identity)
        self.assertEqual('reviewed', json.loads(identity)['identity']['options']['boss_pool'])
        self.assertFalse(json.loads(identity)['identity']['options']['normalize_scaling'])
        self.assertFalse(json.loads(identity)['enemizer']['scaling']['applied'])
        self.assertEqual(b'cleric-event', (self.fixture.install.mods / BOSS_EVENT_PATH).read_bytes())
        # The generic receipt binds the original AP Cathedral hash, and the
        # active file is the native-composed replacement rather than a second
        # launcher-side copy of that input.
        from bb_launcher.core import CATHEDRAL_EVENT_PATH, COMMON_EVENT_PATH
        self.assertEqual(b'native-composed-cathedral-plus-boss',
                         (self.fixture.install.mods / CATHEDRAL_EVENT_PATH).read_bytes())
        self.assertEqual(b'verified-common-overlay',
                         (self.fixture.install.mods / COMMON_EVENT_PATH).read_bytes())
        self.assertEqual(1, len(tools.calls))
        self.assertEqual('reviewed', tools.calls[0]['options'].boss_pool)
        effects = self.fixture.install.mods / 'dvdroot_ps4/sfx/frpg_sfxbnd_m34.ffxbnd.dcx'
        self.assertEqual(b'merged-map-effects', effects.read_bytes())
        workflow.randomize_and_launch(self.fixture.settings(), EnemizerOptions(),
                                     process_is_running=lambda: False)
        self.assertFalse(effects.exists())

    def test_reviewed_pool_with_expanded_release_plans_scripted_fallbacks(self):
        compiler = self.fixture.root / 'DarkScript3.exe'
        compiler.write_bytes(b'pinned compiler')
        tools = ReviewedBossToolchain(self.fixture.root / 'reviewed-tools')
        workflow = LauncherWorkflow(
            self.fixture.repo, toolchain=tools,
            process_launcher=lambda _: [fixtures.Process(10), fixtures.Process(11)],
        )
        from unittest.mock import patch
        with patch('bb_launcher.boss_compiler.ensure_boss_compiler', return_value=compiler):
            prepared = workflow.prepare_seed(
                self.fixture.settings(), EnemizerOptions(boss_pool='reviewed', release_contracts=True))
        # The boss builder applies wakeup and scripted fallbacks at the JS
        # level, so both tranches reach the ordinary plan in boss mode.
        self.assertTrue(tools.calls[0]['release_wakeup'])
        self.assertTrue(tools.calls[0]['release_scripted'])
        options = prepared.identity.options
        self.assertEqual(['contracts', 'wakeup', 'scripted'], options['release_tranches'])
        self.assertEqual(1, options['scripted_fallback_version'])
        with patch('bb_launcher.boss_compiler.ensure_boss_compiler', return_value=compiler):
            plain = workflow.prepare_seed(self.fixture.settings(), EnemizerOptions(boss_pool='reviewed'))
        self.assertFalse(tools.calls[-1]['release_contracts'])
        self.assertIsNone(plain.identity.options['scripted_fallback_version'])
        self.assertEqual({'boss_pool': 'reviewed', 'release_tranches': []},
                         {key: plain.identity.options[key] for key in ('boss_pool', 'release_tranches')})

    def test_reviewed_pool_rejects_legacy_canary_mix(self):
        with self.assertRaisesRegex(ValidationError, 'cannot be combined'):
            self.launch(boss_canary=True, boss_pool='reviewed')

    def test_effect_banks_resolve_per_file_without_active_mod_inputs(self):
        install = self.fixture.install
        names = ['frpg_sfxbnd_m34.ffxbnd.dcx', 'frpg_sfxbnd_m35.ffxbnd.dcx']
        for root, files in ((install.base, names), (install.patch, names[:1]), (install.mods, names)):
            directory = root / 'dvdroot_ps4/sfx'
            directory.mkdir(parents=True, exist_ok=True)
            for name in files:
                (directory / name).write_bytes(str(root).encode())
            (directory / 'frpg_sfxbnd_common.ffxbnd.dcx').write_bytes(b'unrelated')
        self.assertEqual({
            'dvdroot_ps4/sfx/' + names[0]: install.patch / 'dvdroot_ps4/sfx' / names[0],
            'dvdroot_ps4/sfx/' + names[1]: install.base / 'dvdroot_ps4/sfx' / names[1],
        }, encounter_sfx_sources(install))

    def test_reviewed_cache_changes_when_original_effect_bank_changes(self):
        compiler = self.fixture.root / 'DarkScript3.exe'
        compiler.write_bytes(b'pinned compiler')
        bank = self.fixture.install.base / 'dvdroot_ps4/sfx/frpg_sfxbnd_m35.ffxbnd.dcx'
        bank.parent.mkdir(parents=True)
        bank.write_bytes(b'original effects')
        tools = ReviewedBossToolchain(self.fixture.root / 'reviewed-tools')
        workflow = LauncherWorkflow(self.fixture.repo, toolchain=tools,
            process_launcher=lambda _: [fixtures.Process(10), fixtures.Process(11)])
        from unittest.mock import patch
        with patch('bb_launcher.boss_compiler.ensure_boss_compiler', return_value=compiler):
            def launch():
                return workflow.randomize_and_launch(self.fixture.settings(),
                    EnemizerOptions(boss_pool='reviewed'), process_is_running=lambda: False)
            original = launch()
            reused = launch()
            self.assertEqual(original.cache_key, reused.cache_key)
            self.assertTrue(reused.reused)
            bank.write_bytes(b'updated original effects')
            changed = launch()
        self.assertNotEqual(original.cache_key, changed.cache_key)
        self.assertFalse(changed.reused)
        manifest = json.loads((changed.build_path / 'seed-manifest.json').read_text())
        self.assertEqual(sha256_file(bank), manifest['identity']['source_hashes'][
            'dvdroot_ps4/sfx/frpg_sfxbnd_m35.ffxbnd.dcx'])

    def test_boss_inputs_include_shared_area_events_with_update_precedence(self):
        install = self.fixture.install
        key = 'dvdroot_ps4/event/m21.emevd.dcx'
        for layer, content in ((install.base, b'base'), (install.patch, b'update'),
                               (install.mods, b'mod')):
            path = layer / key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        unrelated = install.base / 'dvdroot_ps4/event/unrelated.emevd.dcx'
        unrelated.write_bytes(b'not an area event')
        sources = encounter_event_sources(install)
        self.assertEqual(install.patch / key, sources[key])
        self.assertNotIn('dvdroot_ps4/event/unrelated.emevd.dcx', sources)

    def test_good_pool_selects_exact_chalice_sources_and_never_reads_mods(self):
        donors = self.seed_good_pool_inputs()
        install = self.fixture.install
        selected = source_manifest('watchdog-of-the-old-lords')
        event_key = 'dvdroot_ps4/event/m29.emevd.dcx'
        map_name = selected['source_map']
        map_key = f'dvdroot_ps4/map/MapStudio/{map_name[:-2]}00/{map_name}.msb.dcx'
        for relative in (event_key, map_key, 'dvdroot_ps4/chr/c5010.anibnd.dcx',
                         'dvdroot_ps4/sfx/frpg_sfxbnd_m29a.ffxbnd.dcx'):
            patched = install.patch / relative
            patched.parent.mkdir(parents=True, exist_ok=True)
            patched.write_bytes(b'official update ' + relative.encode())
            modded = install.mods / relative
            modded.parent.mkdir(parents=True, exist_ok=True)
            modded.write_bytes(b'active mod ' + relative.encode())
        unrelated = install.base / 'dvdroot_ps4/event/m29_99_99_00/unselected.emevd.dcx'
        unrelated.parent.mkdir(parents=True)
        unrelated.write_bytes(b'unselected source')
        events = encounter_event_sources(install, chalice=True)
        maps = chalice_map_sources(install)
        characters = encounter_character_sources(install)
        effects = encounter_sfx_sources(install)
        self.assertTrue({unrelated.relative_to(install.base).as_posix()}.isdisjoint(events))
        self.assertTrue(set(events).isdisjoint(
            key for key in events if key.startswith('dvdroot_ps4/event/m29_')))
        self.assertEqual(9, len(maps))
        for key, sources in ((event_key, events), (map_key, maps),
                             ('dvdroot_ps4/chr/c5010.anibnd.dcx', characters),
                             ('dvdroot_ps4/sfx/frpg_sfxbnd_m29a.ffxbnd.dcx', effects)):
            self.assertEqual(install.patch / key, sources[key])
        self.assertNotIn('dvdroot_ps4/event/m29_99_99_00/unselected.emevd.dcx', events)

    def test_good_pool_forwards_mode_and_pins_original_chalice_inputs(self):
        self.seed_good_pool_inputs()
        install = self.fixture.install
        selected = source_manifest('watchdog-of-the-old-lords')
        key = 'dvdroot_ps4/event/m29.emevd.dcx'
        patched = install.patch / key
        patched.parent.mkdir(parents=True, exist_ok=True)
        patched.write_bytes(b'official constructor v1')
        compiler = self.fixture.root / 'DarkScript3.exe'
        compiler.write_bytes(b'pinned compiler')
        tools = ReviewedBossToolchain(self.fixture.root / 'good-tools')
        workflow = LauncherWorkflow(self.fixture.repo, toolchain=tools,
            process_launcher=lambda _: [fixtures.Process(10), fixtures.Process(11)])
        with patch('bb_launcher.boss_compiler.ensure_boss_compiler', return_value=compiler):
            def launch():
                return workflow.randomize_and_launch(self.fixture.settings(),
                    EnemizerOptions(boss_pool='good'), process_is_running=lambda: False)
            first = launch()
            reused = launch()
            self.assertTrue(reused.reused)
            self.assertEqual(first.cache_key, reused.cache_key)
            patched.write_bytes(b'official constructor v2')
            changed = launch()
        self.assertEqual(2, len(tools.calls))
        self.assertEqual({call['options'].boss_pool for call in tools.calls}, {'good'})
        self.assertFalse(changed.reused)
        self.assertNotEqual(first.cache_key, changed.cache_key)
        identity = json.loads((changed.build_path / 'seed-manifest.json').read_text())['identity']
        self.assertEqual('good', identity['options']['boss_pool'])
        self.assertEqual(sha256_file(patched), identity['source_hashes'][key])
        self.assertIn('dvdroot_ps4/event/m29.emevd.dcx', identity['source_hashes'])
        self.assertIn('dvdroot_ps4/chr/c5010.anibnd.dcx', identity['source_hashes'])

    def test_good_builder_stages_donor_maps_and_ap_overrides_without_nested_constructors(self):
        self.seed_good_pool_inputs()
        install = self.fixture.install
        selected = source_manifest('beast-possessed-soul')
        event_relative = 'dvdroot_ps4/event/' + selected['event_file']
        source = install.patch / event_relative
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(b'updated original BPS constructor')
        modded = install.mods / event_relative
        modded.parent.mkdir(parents=True, exist_ok=True)
        modded.write_bytes(b'modded constructor')
        compiler = self.fixture.root / 'DarkScript3.exe'
        compiler.write_bytes(b'pinned compiler')
        tool_root = self.fixture.root / 'builder-tools'
        builder = tool_root / 'tools/BBBossEncounterBuilder/BBBossEncounterBuilder.exe'
        writer = tool_root / 'tools/BBEnemizerWriter.exe'
        for executable in (builder, writer):
            executable.parent.mkdir(parents=True, exist_ok=True)
            executable.write_bytes(b'tool')
        commands = []

        def runner(command, _cwd, _progress):
            commands.append(command)
            args = {command[index]: command[index + 1]
                    for index in range(len(command) - 1) if command[index].startswith('--')}
            self.assertEqual('good', args['--pool'])
            self.assertFalse((Path(args['--events']) / selected['event_file']).exists())
            self.assertEqual(b'AP rewritten arena event',
                             (Path(args['--event-overrides']) / Path(BOSS_EVENT_PATH).name).read_bytes())
            map_name = selected['source_map']
            self.assertTrue((Path(args['--maps']) / f'{map_name[:-2]}00' / f'{map_name}.msb.dcx').is_file())
            self.assertEqual(b'base watchdog character',
                             (Path(args['--characters']) / 'c5010.anibnd.dcx').read_bytes())
            output = Path(args['--output'])
            output.mkdir()
            (output / 'boss-encounters-report.json').write_text(json.dumps({
                'format': 'bb-boss-encounters-v1', 'applied': True, 'files': [{'path': 'fixture'}]}))
            (output / 'bb-enemizer-plan.json').write_text('{}')

        toolchain = EnemizerToolchain(self.fixture.repo, app_root=tool_root, runner=runner)
        ap_event = self.fixture.root / 'ap-arena.emevd.dcx'
        ap_event.write_bytes(b'AP rewritten arena event')
        def ordinary_plan(**kwargs):
            path = kwargs['output_root'] / 'ordinary-plan.json'
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('{}')
            return EnemizerBuild(self.fixture.maps, {}, sha256_file(path), path)
        with patch.object(toolchain, 'build', side_effect=ordinary_plan):
            toolchain.build_boss_encounters(
                options=EnemizerOptions(boss_pool='good'), install=install,
                input_binder=self.fixture.suppression, darkscript=compiler,
                event_overrides={BOSS_EVENT_PATH: ap_event},
                output_root=self.fixture.root / 'direct-good', map_studio_source=self.fixture.maps,
                seed='fixture:1', progress=lambda _: None,
            )
        self.assertEqual(1, len(commands))
        self.assertNotIn('--darkscript', commands[0])


    def custom_command(self, selection):
        """The boss builder command for a custom pool, with its staged inputs."""
        self.seed_good_pool_inputs()
        tool_root = self.fixture.root / f'custom-tools-{len(selection)}'
        for executable in (tool_root / 'tools/BBBossEncounterBuilder/BBBossEncounterBuilder.exe',
                           tool_root / 'tools/BBEnemizerWriter.exe'):
            executable.parent.mkdir(parents=True, exist_ok=True)
            executable.write_bytes(b'tool')
        seen = {}

        def runner(command, _cwd, _progress):
            args = {command[index]: command[index + 1]
                    for index in range(len(command) - 1) if command[index].startswith('--')}
            seen.update(args, chalice_maps=sorted(
                path.name for path in Path(args['--maps']).rglob('m29_*.msb.dcx')))
            output = Path(args['--output'])
            output.mkdir()
            (output / 'boss-encounters-report.json').write_text(json.dumps({
                'format': 'bb-boss-encounters-v1', 'applied': True, 'files': [{'path': 'fixture'}]}))
            (output / 'bb-enemizer-plan.json').write_text('{}')

        toolchain = EnemizerToolchain(self.fixture.repo, app_root=tool_root, runner=runner)

        def ordinary_plan(**kwargs):
            path = kwargs['output_root'] / 'ordinary-plan.json'
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('{}')
            return EnemizerBuild(self.fixture.maps, {}, sha256_file(path), path)
        with patch.object(toolchain, 'build', side_effect=ordinary_plan):
            toolchain.build_boss_encounters(
                options=EnemizerOptions(boss_pool='custom', boss_selection=selection),
                install=self.fixture.install, input_binder=self.fixture.suppression,
                darkscript=None, event_overrides={},
                output_root=self.fixture.root / f'direct-custom-{len(selection)}',
                map_studio_source=self.fixture.maps, seed='fixture:1', progress=lambda _: None,
            )
        return seen

    def test_custom_pool_passes_the_selection_and_reads_chalice_files_only_when_chosen(self):
        chalice = self.custom_command(('abhorrent-beast', 'ludwig'))
        self.assertEqual(('custom', 'abhorrent-beast,ludwig'), (chalice['--pool'], chalice['--bosses']))
        self.assertTrue(chalice['chalice_maps'])
        main = self.custom_command(('blood-starved-beast', 'ludwig', 'orphan-of-kos'))
        self.assertEqual('blood-starved-beast,ludwig,orphan-of-kos', main['--bosses'])
        self.assertEqual([], main['chalice_maps'])

    def test_cusa00900_stages_one_official_alternate_for_two_missing_donors(self):
        from tools.bb_enemizer.chalice_source_profiles import ALTERNATE_PATH

        self.seed_good_pool_inputs()
        install = replace(self.fixture.install, serial='CUSA00900')
        self.fixture.install = install
        for donor in ('undead-giant', 'beast-possessed-soul'):
            name = source_manifest(donor)['source_map']
            relative = f'dvdroot_ps4/map/MapStudio/{name[:-2]}00/{name}.msb.dcx'
            (install.base / relative).unlink()
            # Active mods cannot satisfy a missing original donor.
            mod = install.mods / relative
            mod.parent.mkdir(parents=True, exist_ok=True)
            mod.write_bytes(b'foreign donor')
        alternate_key = 'dvdroot_ps4/map/MapStudio/' + ALTERNATE_PATH
        for layer, content in ((install.base, b'base alternate'),
                               (install.patch, b'official alternate'),
                               (install.mods, b'foreign alternate')):
            path = layer / alternate_key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        maps = chalice_map_sources(install)
        self.assertEqual(8, len(maps))
        self.assertEqual(install.patch / alternate_key, maps[alternate_key])
        with patch.object(self, 'seed_good_pool_inputs'):
            command = self.custom_command(('undead-giant', 'beast-possessed-soul', 'ludwig'))
        self.assertEqual(8, len(command['chalice_maps']))
        self.assertIn(Path(ALTERNATE_PATH).name, command['chalice_maps'])
        (install.base / alternate_key).unlink()
        (install.patch / alternate_key).unlink()
        with self.assertRaises(ValidationError):
            chalice_map_sources(install)

    def test_custom_pool_identity_records_the_selection_and_refuses_unfillable_ones(self):
        tools = ReviewedBossToolchain(self.fixture.root / 'custom-identity-tools')
        workflow = LauncherWorkflow(
            self.fixture.repo, toolchain=tools,
            process_launcher=lambda _: [fixtures.Process(10), fixtures.Process(11)],
        )
        selection = ('blood-starved-beast', 'ludwig', 'orphan-of-kos')
        result = workflow.randomize_and_launch(
            self.fixture.settings(), EnemizerOptions(boss_pool='custom', boss_selection=selection),
            process_is_running=lambda: False)
        options = json.loads(result.build_path.joinpath('seed-manifest.json').read_text())['identity']['options']
        self.assertEqual(('custom', list(selection)), (options['boss_pool'], options['boss_selection']))
        self.assertEqual(selection, tools.calls[0]['options'].boss_selection)
        with self.assertRaisesRegex(ValidationError, "select at least one boss"):
            workflow.randomize_and_launch(
                self.fixture.settings(), EnemizerOptions(boss_pool='custom', boss_selection=()),
                process_is_running=lambda: False)
        # Oversized bosses alone are accepted: Micolash keeps his vanilla fight.
        workflow.prepare_seed(self.fixture.settings(),
                              EnemizerOptions(boss_pool='custom', boss_selection=('cleric-beast', 'rom')))
        reviewed = workflow.prepare_seed(self.fixture.settings(), EnemizerOptions(boss_pool='reviewed'))
        self.assertNotIn('boss_selection', reviewed.identity.options)


if __name__ == '__main__':
    unittest.main()
