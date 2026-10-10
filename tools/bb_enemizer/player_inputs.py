"""Validate locally extracted enemy data against the exact installed inputs."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path


def digest(path: Path) -> str:
    if not path.is_file() or path.is_symlink():
        raise ValueError(f'player input is not a regular file: {path}')
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_player_inputs(root: Path, *, maps: Path, gameparam: Path, paramdef: Path) -> None:
    if root.is_symlink() or maps.is_symlink():
        raise ValueError('player input directories must not be symbolic links')
    receipt_path = root / 'player-inputs.json'
    digest(receipt_path)
    receipt = json.loads(receipt_path.read_text(encoding='utf-8'))
    expected = {'enemy-inventory.tsv', 'scaling-params.json', 'archetype-facts.json'}
    if (receipt.get('format') != 'bb-player-inputs-v1'
            or receipt.get('gameparam_sha256') != digest(gameparam)
            or receipt.get('paramdef_sha256') != digest(paramdef)
            or set(receipt.get('files', {})) != expected):
        raise ValueError('player input receipt does not match the original parameters')
    for name in expected:
        if digest(root / name) != receipt['files'][name]:
            raise ValueError('extracted player input differs from its receipt')
    actual = {}
    for path in maps.rglob('*'):
        if path.is_symlink():
            raise ValueError(f'player maps must not contain symbolic links: {path}')
        if path.is_file() and path.name.lower().endswith(('.msb', '.msb.dcx')):
            actual[path.relative_to(maps).as_posix()] = digest(path)
    if not actual or receipt.get('maps') != actual:
        raise ValueError('player input receipt does not match the original maps')
