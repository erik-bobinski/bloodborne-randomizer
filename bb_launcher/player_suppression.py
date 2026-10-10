"""Build the AP suppression binder from the player's archives, outside the game.

The shipped template contains patch instructions. Original row names are read
locally to reproduce the historical plan hash used by existing AP seeds.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import tempfile

from .core import ValidationError, sha256_file

FORMAT = 'bb-player-suppression-template-v1'
POLICY = 'EquipParamGoods:1310,2000,2010,2020,2050,2060,2070,2080,2110,2120,2130,2140:properStrength,properAgility,properMagic,properFaith=0:v1'


def restore_plan(template: dict, names: dict) -> bytes:
    if template.get('format') != FORMAT:
        raise ValidationError('unsupported player suppression template')
    plan = copy.deepcopy(template['plan'])
    if plan.get('format') != 'bb-vanilla-suppression-plan-v2' or not plan.get('edits'):
        raise ValidationError('suppression template has no supported edits')
    for edit in plan['edits']:
        lot = edit['item_lot_id']
        labels = names.get(lot)
        if edit.get('lot_name') is not None:
            raise ValidationError('suppression template must not contain original row names')
        if not isinstance(labels, list) or len(labels) != 1 or not isinstance(labels[0], str):
            raise ValidationError(f'installed ItemLot {lot} has no unique row name')
        edit['lot_name'] = labels[0]
    raw = (json.dumps(plan, indent=2) + '\n').encode('utf-8')
    if hashlib.sha256(raw).hexdigest() != template.get('plan_sha256'):
        raise ValidationError('installed item-lot names do not reproduce the reviewed suppression plan')
    return raw


def build_player_suppression(*, gameparam: Path, paramdef: Path, cache_root: Path,
                             template_path: Path, writer: list[str], runner,
                             cwd: Path, progress, protected_roots=()) -> tuple[Path, Path]:
    gameparam, paramdef, cache_root, template_path = (
        Path(path).expanduser().resolve() for path in (gameparam, paramdef, cache_root, template_path))
    for protected in protected_roots:
        protected = Path(protected).resolve()
        if cache_root == protected or cache_root.is_relative_to(protected):
            raise ValidationError('suppression cache must be outside the game installation')
    template_bytes = template_path.read_bytes()
    template = json.loads(template_bytes)
    identity = {'format': 'bb-player-suppression-cache-v1',
                'gameparam': sha256_file(gameparam), 'paramdef': sha256_file(paramdef),
                'template': hashlib.sha256(template_bytes).hexdigest(), 'writer_command': list(map(str, writer)),
                'writer_files': {str(Path(arg).resolve()): sha256_file(Path(arg))
                                 for arg in writer if Path(arg).is_file()}}
    if not identity['writer_files']:
        raise ValidationError('suppression writer has no hashable build input')
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    target = cache_root / key

    def verified(directory):
        if directory.is_symlink():
            raise ValidationError('suppression cache must not be a symbolic link')
        receipt = json.loads((directory / 'player-suppression-receipt.json').read_text())
        expected_files = {'gameparam.parambnd.dcx', 'build-manifest.json', 'suppression-plan.json', 'item-lot-names.json'}
        if receipt.get('identity') != identity or set(receipt.get('files', {})) != expected_files:
            raise ValidationError('suppression cache identity or file set changed')
        for name, digest in receipt['files'].items():
            path = directory / name
            if path.is_symlink() or not path.is_file() or sha256_file(path) != digest:
                raise ValidationError(f'suppression cache file changed: {name}')
        if sha256_file(directory / 'suppression-plan.json') != template['plan_sha256']:
            raise ValidationError('suppression cache plan does not match the reviewed plan')
        manifest = json.loads((directory / 'build-manifest.json').read_text())
        if (manifest.get('format') != 'bb-vanilla-suppression-build-v1'
                or manifest.get('output_relative_path') != 'param/gameparam/gameparam.parambnd.dcx'
                or manifest.get('hunter_tool_requirements') != POLICY
                or manifest.get('installed') is not False
                or manifest.get('source_gameparam_sha256') != identity['gameparam']
                or manifest.get('source_paramdef_sha256') != identity['paramdef']
                or manifest.get('plan_sha256') != template['plan_sha256']
                or manifest.get('output_gameparam_sha256') != receipt['files']['gameparam.parambnd.dcx']):
            raise ValidationError('suppression cache manifest disagrees with its inputs or output')
        return directory / 'gameparam.parambnd.dcx', directory / 'build-manifest.json'

    if target.exists():
        return verified(target)
    cache_root.mkdir(parents=True, exist_ok=True)
    progress('Building Archipelago parameters from the installed game...')
    with tempfile.TemporaryDirectory(prefix='.suppression-', dir=cache_root) as temporary:
        staging = Path(temporary) / 'result'
        staging.mkdir()
        names = staging / 'item-lot-names.json'
        runner([*writer, '--suppression-lot-names', str(gameparam), str(names)], cwd, progress)
        plan = staging / 'suppression-plan.json'
        plan.write_bytes(restore_plan(template, json.loads(names.read_text(encoding='utf-8'))))
        binder = staging / 'gameparam.parambnd.dcx'
        runner([*writer, str(plan), str(gameparam), str(paramdef), str(binder), '--apply'], cwd, progress)
        if sha256_file(gameparam) != identity['gameparam'] or sha256_file(paramdef) != identity['paramdef']:
            raise ValidationError('installed parameter archives changed during suppression build')
        if (sha256_file(template_path) != identity['template']
                or any(sha256_file(Path(path)) != digest for path, digest in identity['writer_files'].items())):
            raise ValidationError('suppression template or writer changed during the build')
        output_hash = sha256_file(binder)
        if output_hash == identity['gameparam']:
            raise ValidationError('suppression writer left the parameters unchanged')
        manifest = {'format': 'bb-vanilla-suppression-build-v1',
                    'source_gameparam_sha256': identity['gameparam'],
                    'source_paramdef_sha256': identity['paramdef'],
                    'plan_sha256': template['plan_sha256'], 'hunter_tool_requirements': POLICY,
                    'output_gameparam_sha256': output_hash,
                    'output_relative_path': 'param/gameparam/gameparam.parambnd.dcx', 'installed': False}
        (staging / 'build-manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        receipt = {'identity': identity, 'files': {p.name: sha256_file(p) for p in staging.iterdir()}}
        (staging / 'player-suppression-receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
        verified(staging)
        try:
            staging.rename(target)
        except FileExistsError:
            # Another process may have completed the same deterministic build.
            return verified(target)
    return verified(target)
