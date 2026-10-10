"""Synthetic output for testing the native player-input process boundary."""
import hashlib
import json
from pathlib import Path


def write_player_inputs(output, maps, gameparam, paramdef):
    output, maps, gameparam, paramdef = map(Path, (output, maps, gameparam, paramdef))
    output.mkdir(parents=True)
    (output / 'enemy-inventory.tsv').write_text('map_path\tmap_name\n')
    (output / 'scaling-params.json').write_text('{}')
    (output / 'archetype-facts.json').write_text('{}')
    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()
    receipt = {'format': 'bb-player-inputs-v1', 'gameparam_sha256': digest(gameparam),
               'paramdef_sha256': digest(paramdef),
               'maps': {p.relative_to(maps).as_posix(): digest(p)
                        for p in maps.rglob('*') if p.is_file() and p.name.endswith(('.msb', '.msb.dcx'))},
               'files': {p.name: digest(p) for p in output.iterdir()}}
    (output / 'player-inputs.json').write_text(json.dumps(receipt))
