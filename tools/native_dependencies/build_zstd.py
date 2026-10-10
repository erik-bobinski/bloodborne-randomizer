"""Build the reviewed zstd 1.4.5 sources with an explicit Windows x64 toolchain.

This is a development dependency build. It does not replace packaged dependencies
or certify the compiler/runtime redistribution requirements.
"""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import zipfile

try:
    from .collect_sources import verify, digest
except ImportError:
    from collect_sources import verify, digest

MSVC_VERSION = '14.44.35207'
SDK_VERSION = '10.0.26100.0'
SOURCE_GROUPS = ('common', 'compress', 'decompress', 'deprecated', 'dictBuilder')
EXPECTED_IMPORTS = {'kernel32.dll', 'vcruntime140.dll',
                    'api-ms-win-crt-heap-l1-1-0.dll', 'api-ms-win-crt-runtime-l1-1-0.dll',
                    'api-ms-win-crt-stdio-l1-1-0.dll', 'api-ms-win-crt-time-l1-1-0.dll',
                    'api-ms-win-crt-utility-l1-1-0.dll'}


def collect_notices(source, paths, output):
    """Preserve exact opening copyright/license comments for compiled inputs."""
    output.mkdir()
    records = {}
    for name in ('LICENSE', 'COPYING'):
        data = (source/name).read_bytes()
        (output/name).write_bytes(data)
        records[name] = hashlib.sha256(data).hexdigest()
    for path in sorted(set(paths)):
        data = path.read_bytes()
        match = re.match(rb'\s*(/\*.*?\*/)', data, re.DOTALL)
        if not match or b'copyright' not in match[1].lower():
            raise ValueError('Compiled input needs an explicit notice review: ' + str(path))
        relative = path.relative_to(source).as_posix()+'.notice.txt'
        target = output/relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(match[1])
        records[relative] = hashlib.sha256(match[1]).hexdigest()
    (output/'README.txt').write_text(
        'These notices are copied byte-for-byte from the pinned source inputs.\n'
        'The source-built zstd profile selects the BSD option where offered.\n'
        'divsufsort retains its separate MIT permission notice; COPYING preserves\n'
        'the upstream alternate GPL text without changing that selection.\n'
        'Microsoft compiler/runtime redistribution review is separate.\n', encoding='utf-8')
    records['README.txt'] = digest(output/'README.txt')
    return records


def smoke(binary):
    """Exercise the built public C API using only deterministic synthetic data."""
    dll = ctypes.CDLL(str(binary.resolve()))
    dll.ZSTD_versionNumber.restype = ctypes.c_uint
    if dll.ZSTD_versionNumber() != 10405:
        raise ValueError('Built library is not zstd 1.4.5')
    dll.ZSTD_compressBound.argtypes = [ctypes.c_size_t]
    dll.ZSTD_compressBound.restype = ctypes.c_size_t
    dll.ZSTD_compress.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p,
                                 ctypes.c_size_t, ctypes.c_int]
    dll.ZSTD_compress.restype = ctypes.c_size_t
    dll.ZSTD_decompress.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t]
    dll.ZSTD_decompress.restype = ctypes.c_size_t
    dll.ZSTD_isError.argtypes = [ctypes.c_size_t]
    dll.ZSTD_isError.restype = ctypes.c_uint
    samples = [b'', b'a', b'local source build\x00'*8192,
               b''.join(hashlib.sha256(str(i).encode()).digest() for i in range(4096))]
    results = []
    for index, data in enumerate(samples):
        for level in (1, 3, 9):
            capacity = dll.ZSTD_compressBound(len(data))
            compressed = ctypes.create_string_buffer(capacity)
            length = dll.ZSTD_compress(compressed, capacity, data, len(data), level)
            if dll.ZSTD_isError(length):
                raise ValueError('Native compression smoke failed')
            restored = ctypes.create_string_buffer(max(len(data), 1))
            size = dll.ZSTD_decompress(restored, len(data), compressed, length)
            if dll.ZSTD_isError(size) or size != len(data) or restored.raw[:size] != data:
                raise ValueError('Native decompression smoke failed')
            results.append({'sample': index, 'bytes': len(data), 'level': level,
                            'compressed_bytes': length, 'roundtrip': True})
    return results


def build(sources, work, visual_studio, windows_sdk):
    if os.name != 'nt':
        raise ValueError('The reviewed toolchain profile requires Windows')
    sources, work = sources.resolve(), work.resolve()
    verified = verify(sources)
    if work.exists():
        raise ValueError('Native dependency work directory must be new')
    msvc = visual_studio.resolve()/'VC/Tools/MSVC'/MSVC_VERSION
    sdk = windows_sdk.resolve()
    compiler = msvc/'bin/Hostx64/x64'
    includes = [msvc/'include'] + [sdk/'Include'/SDK_VERSION/part for part in ('ucrt', 'shared', 'um')]
    libraries = [msvc/'lib/x64'] + [sdk/'Lib'/SDK_VERSION/part/'x64' for part in ('ucrt', 'um')]
    for path in [compiler/'cl.exe', compiler/'link.exe', compiler/'dumpbin.exe', *includes, *libraries]:
        if not path.exists():
            raise ValueError('Missing pinned native toolchain input: ' + str(path))
    work.mkdir(parents=True)
    source = work/'source'
    with zipfile.ZipFile(sources/'zstd-1.4.5.zip') as archive:
        # verify() checks every member against the independently pinned inventory.
        archive.extractall(source)
    source_files = sorted(path for group in SOURCE_GROUPS for path in (source/'lib'/group).glob('*.c'))
    if len(source_files) != 32 or len({p.name for p in source_files}) != 32:
        raise ValueError('Reviewed zstd compilation unit set changed')
    binary = work/'libzstd.dll'
    command = [str(compiler/'cl.exe'), '/nologo', '/Bv', '/LD', '/MD', '/O2', '/W3', '/showIncludes',
               '/DNDEBUG', '/DZSTD_DLL_EXPORT=1', '/DZSTD_MULTITHREAD', '/DZSTD_LEGACY_SUPPORT=0',
               '/DXXH_NAMESPACE=ZSTD_', '/DZSTD_HEAPMODE=0', '/D_CRT_SECURE_NO_WARNINGS',
               '/I'+str(source/'lib'), '/I'+str(source/'lib/common'),
               *map(str, source_files), '/link', '/OUT:'+str(binary), '/Brepro', '/VERBOSE:LIB']
    environment = dict(os.environ)
    for key in list(environment):
        if key.upper() in {'CL', '_CL_', 'LINK', '_LINK_', 'LIBPATH'}:
            environment.pop(key)
    environment.update({'PATH': str(compiler)+';'+str(Path(os.environ['SystemRoot'])/'System32'),
                        'INCLUDE': ';'.join(map(str, includes)), 'LIB': ';'.join(map(str, libraries)),
                        'VSLANG': '1033'})
    with (work/'build.log').open('w', encoding='utf-8') as log:
        subprocess.run(command, cwd=work, env=environment, stdout=log, stderr=subprocess.STDOUT, check=True)
    dependencies = subprocess.check_output([str(compiler/'dumpbin.exe'), '/dependents', str(binary)],
                                           env=environment, text=True)
    (work/'dependents.txt').write_text(dependencies, encoding='utf-8')
    imports = sorted(set(re.findall(r'^\s+([\w.-]+\.dll)\s*$', dependencies, re.MULTILINE | re.IGNORECASE)))
    if {name.lower() for name in imports} != EXPECTED_IMPORTS:
        raise ValueError('Native imports changed; runtime dependency review required')
    # Retain compiler trace inputs as evidence, including selected SDK headers and
    # searched import libraries. The log itself remains part of the build record.
    observed = {}
    for line in (work/'build.log').read_text(encoding='utf-8').splitlines():
        value = None
        if 'Note: including file:' in line:
            value = line.split('Note: including file:', 1)[1].strip()
        elif line.strip().startswith('Searching ') and line.strip().endswith('.lib:'):
            value = line.strip()[len('Searching '):-1]
        if value:
            path = Path(value)
            if path.is_file(): observed[str(path.resolve())] = digest(path)
    inputs = verified['packages']['zstd-1.4.5']['files']
    for relative, expected in inputs.items():
        if digest(source/relative) != expected:
            raise ValueError('Dependency source changed during compilation: ' + relative)
    notice_inputs = source_files + [Path(path) for path in observed if Path(path).is_relative_to(source)]
    notices = collect_notices(source, notice_inputs, work/'licenses')
    result = {'format': 'bb-zstd-source-build-v1', 'status': 'development',
              'source_revision': verified['packages']['zstd-1.4.5']['upstream']['revision'],
              'source_zip_sha256': digest(sources/'zstd-1.4.5.zip'),
              'source_files': {p.relative_to(source).as_posix(): digest(p) for p in source_files},
              'msvc_version': MSVC_VERSION, 'windows_sdk_version': SDK_VERSION,
              'compiler_binaries': {name: digest(compiler/name) for name in
                                    ('cl.exe', 'c1.dll', 'c2.dll', 'link.exe', 'dumpbin.exe')},
              'observed_build_inputs': observed, 'command': command,
              'include_paths': list(map(str, includes)), 'library_paths': list(map(str, libraries)),
              'build_log_sha256': digest(work/'build.log'), 'imports': imports,
              'notice_sha256': notices,
              'binary_sha256': digest(binary), 'smoke': smoke(binary),
              'remaining': ['Native runtime notice and redistribution review',
                            'Managed wrapper source build and integration', 'Release acceptance tests']}
    (work/'build-record.json').write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sources', required=True, type=Path)
    parser.add_argument('--work', required=True, type=Path)
    parser.add_argument('--visual-studio', required=True, type=Path)
    parser.add_argument('--windows-sdk', required=True, type=Path)
    args = parser.parse_args()
    result = build(args.sources, args.work, args.visual_studio, args.windows_sdk)
    print(json.dumps({'binary_sha256': result['binary_sha256'], 'imports': result['imports'],
                      'smoke_cases': len(result['smoke'])}, indent=2))
