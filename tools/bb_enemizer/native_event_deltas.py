"""Apply event edits using instruction references into the player's game.

Distribution data contains references, changed operand bytes, and authored
instructions. Original events are supplied by the native reader at runtime.
This module never reads the private research database or source-script catalog.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import json

from .native_events import fingerprint

FORMAT = 'bb-native-event-deltas-v1'


def instruction_key(instruction: dict) -> tuple:
    return (instruction['bank'], instruction['id'], instruction['arg_data'], instruction['layer'])


def encode_instruction(instruction: dict) -> bytes:
    return base64.b64decode(instruction['arg_data'], validate=True)


class DeltaBuilder:
    """Development-only conversion of reviewed bytecode to reference patches.

    Do not package this instance's original records. Only finish() is exported.
    """

    def __init__(self, originals: dict):
        self.originals = originals
        self.exact = {}
        self.shapes = {}
        self.dependencies = {}
        self.cache = {}
        for filename, file in sorted(originals.items()):
            for event in file['events']:
                if fingerprint(event) != file['fingerprints'].get(str(event['id'])):
                    raise ValueError('original native fingerprint mismatch')
                for index, instruction in enumerate(event['instructions']):
                    reference = [filename, event['id'], index]
                    key = instruction_key(instruction)
                    self.exact.setdefault(key, reference)
                    data = encode_instruction(instruction)
                    shape = key[:2] + (len(data),)
                    self.shapes.setdefault(shape, {}).setdefault(key, (reference, data, instruction['layer']))

    def _reference(self, reference):
        filename, eid, _index = reference
        self.dependencies.setdefault(filename, {})[str(eid)] = self.originals[filename]['fingerprints'][str(eid)]
        return reference

    def instruction(self, instruction: dict) -> dict:
        key = instruction_key(instruction)
        if key in self.cache:
            return copy.deepcopy(self.cache[key])
        exact = self.exact.get(key)
        if exact is not None:
            result = {'copy': self._reference(exact)}
        else:
            data = encode_instruction(instruction)
            candidates = self.shapes.get(key[:2] + (len(data),), {})
            if candidates:
                reference, old, layer = min(candidates.values(), key=lambda item:
                    sum(a != b for a, b in zip(item[1], data)) + (item[2] != instruction['layer']))
                result = {'copy': self._reference(reference)}
                changes = [[i, value] for i, value in enumerate(data) if value != old[i]]
                if changes:
                    result['bytes'] = changes
                if layer != instruction['layer']:
                    result['layer'] = instruction['layer']
            else:
                # An opcode/argument shape absent from the originals must be
                # reviewed as authored code by the development catalog export.
                result = {'authored': copy.deepcopy(instruction)}
        self.cache[key] = result
        return copy.deepcopy(result)

    def event(self, event: dict) -> dict:
        if event.get('name') is not None:
            raise ValueError('event names require a separate provenance review')
        return {
            'id': event['id'], 'rest_behavior': event['rest_behavior'],
            'instructions': [self.instruction(i) for i in event['instructions']],
            'parameters': copy.deepcopy(event['parameters']),
            'fingerprint': fingerprint(event),
        }

    def finish(self, events: dict) -> dict:
        return {'format': FORMAT, 'dependencies': copy.deepcopy(self.dependencies), 'events': events}


class NativeEventDeltas:
    def __init__(self, data: dict, originals: dict):
        if data.get('format') != FORMAT:
            raise ValueError('unsupported native event delta format')
        self.data = data
        self.events = {}
        for filename, requirements in data['dependencies'].items():
            if filename not in originals:
                raise ValueError(f'missing player event file: {filename}')
            records = originals[filename]['events']
            events = {event['id']: event for event in records}
            if len(events) != len(records):
                raise ValueError('duplicate original event identity')
            for eid, expected in requirements.items():
                event = events.get(int(eid))
                if event is None or fingerprint(event) != expected:
                    raise ValueError(f'unsupported player event: {filename} / {eid}')
                self.events[filename, int(eid)] = event

    def instruction(self, operation: dict) -> dict:
        if 'authored' in operation:
            if set(operation) != {'authored'}:
                raise ValueError('ambiguous authored instruction')
            instruction = copy.deepcopy(operation['authored'])
            encode_instruction(instruction)
            return instruction
        if set(operation) - {'copy', 'bytes', 'layer'} or 'copy' not in operation:
            raise ValueError('unknown native instruction edit')
        filename, eid, index = operation['copy']
        if (filename, eid) not in self.events:
            raise ValueError('instruction reference has no verified original')
        instructions = self.events[filename, eid]['instructions']
        if type(index) is not int or not 0 <= index < len(instructions):
            raise ValueError('instruction reference is out of range')
        result = copy.deepcopy(instructions[index])
        data = bytearray(encode_instruction(result))
        seen = set()
        for offset, value in operation.get('bytes', []):
            if type(offset) is not int or not 0 <= offset < len(data) or offset in seen:
                raise ValueError('invalid or duplicate operand byte offset')
            if type(value) is not int or not 0 <= value <= 255:
                raise ValueError('invalid operand byte value')
            seen.add(offset)
            data[offset] = value
        result['arg_data'] = base64.b64encode(data).decode()
        if 'layer' in operation:
            layer = operation['layer']
            if layer is not None and (type(layer) is not int or not 0 <= layer <= 0xffffffff):
                raise ValueError('invalid instruction layer')
            result['layer'] = layer
        return result

    def event(self, key: str) -> dict:
        delta = self.data['events'][key]
        result = {
            'id': delta['id'], 'rest_behavior': delta['rest_behavior'], 'name': None,
            'instructions': [self.instruction(i) for i in delta['instructions']],
            'parameters': copy.deepcopy(delta['parameters']),
        }
        if fingerprint(result) != delta['fingerprint']:
            raise ValueError('native delta output fingerprint differs')
        return result
