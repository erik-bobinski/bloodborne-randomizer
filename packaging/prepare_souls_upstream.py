"""Prepare a pinned, GPL-bearing upstream library for Bloodborne native writers.

Original upstream license is retained; modifications are recorded in PROFILE.json.
This is a source-preparation step, not a release compliance certificate.
"""
import argparse
import json
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET

PIN = 'f2192ec0de9ec81b975cc5e622481daad0945d67'
LICENSE_SHA256 = '3743f7a4ab5132f7dbeb88e68097657ab8374e74b46b6402efbe80ccfb1b6488'


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError('Pinned texture source changed; PC-only profile requires review')
    return text.replace(old, new)


def prepare(source, output):
    source, output = source.resolve(), output.resolve()
    if output.is_relative_to(source):
        raise ValueError("Output must be outside the upstream checkout")
    revision = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip()
    if revision != PIN or subprocess.check_output(['git', '-C', str(source), 'status', '--porcelain']).strip():
        raise ValueError('Requires the clean, pinned SoulsFormatsNEXT checkout')
    if output.exists():
        raise ValueError('Output already exists; use a new source snapshot directory')
    upstream_license = subprocess.check_output(['git', '-C', str(source), 'show', PIN + ':LICENSE'])
    if hashlib.sha256(upstream_license).hexdigest() != LICENSE_SHA256:
        raise ValueError('Pinned upstream license differs from reviewed bytes')
    names = subprocess.check_output(['git', '-C', str(source), 'ls-files', '-z']).decode().split('\0')
    omitted = {'SoulsFormats/Formats/TPF/Headerizer.cs', 'SoulsFormats/Formats/TPF/SecretHeaderizer.cs'}
    for name in names:
        if not name or name in omitted or not name.startswith('SoulsFormats/'):
            continue
        target = output / 'SoulsFormatsNEXT' / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / name, target)
    (output/'SoulsFormatsNEXT/LICENSE').write_bytes(upstream_license)
    (output/'SoulsFormatsNEXT/README.md').write_bytes(subprocess.check_output(
        ['git', '-C', str(source), 'show', PIN + ':README.md']))
    library = output / 'SoulsFormatsNEXT/SoulsFormats'
    project = library / 'SoulsFormats.csproj'
    tree = ET.parse(project)
    # This helper references only netstandard2.1. Do not restore an unused net48
    # target or conflicting copies of the encoding package for the source build.
    frameworks = tree.getroot().find('PropertyGroup/TargetFrameworks')
    if frameworks is None or frameworks.text != 'net48;netstandard2.1':
        raise ValueError('Pinned library target frameworks changed')
    frameworks.tag, frameworks.text = 'TargetFramework', 'netstandard2.1'
    for group in tree.getroot().findall('ItemGroup'):
        for package in list(group.findall('PackageReference')):
            if package.get('Include') in ('DrSwizzler', 'BouncyCastle.Cryptography', 'System.ValueTuple') or (
                package.get('Include') == 'System.Text.Encoding.CodePages' and package.get('Version') == '4.7.0'
            ):
                group.remove(package)
    ET.indent(tree, space='  ')
    tree.write(project, encoding='utf-8')
    for relative, unused_import in (
        ('Formats/Morpheme/MorphemeBundle/MorphemeFileHeader.cs', 'using Org.BouncyCastle.Crypto.Agreement.Srp;'),
        ('Formats/DCX.cs', 'using Org.BouncyCastle.Security;'),
    ):
        path = library/relative
        text = replace_once(path.read_text(encoding='utf-8-sig'), unused_import+'\n', '')
        path.write_text('// Modified 2026-10-10: removed unused BouncyCastle import; no behavior changes.\n'+text,
                        encoding='utf-8')
    tpf = library / 'Formats/TPF/TPF.cs'
    text = tpf.read_text(encoding='utf-8-sig')
    start = text.index('                Header = new TexHeader();')
    end = text.index('\n            internal Texture(BinaryReaderEx', start)
    text = text[:start] + ('                throw new NotSupportedException("This build supports PC textures only.");\n'
                           '            }\n') + text[end:]
    text = replace_once(text, '            Platform = br.GetEnum8<TPFPlatform>(0xC);',
        '            Platform = br.GetEnum8<TPFPlatform>(0xC);\n'
        '            if (Platform != TPFPlatform.PC) throw new NotSupportedException("PC textures only.");')
    text = replace_once(text, '                    Header.DXGIFormat = (int)Headerizer.textureFormatMap[Format];',
        '                    throw new NotSupportedException("PC textures only.");')
    text = replace_once(text, '                return Headerizer.Headerize(this);',
        '                if (Platform != TPFPlatform.PC) throw new NotSupportedException("PC textures only.");\n'
        '                return Bytes;')
    tpf.write_text('// Modified 2026-10-10: PC-only texture profile; see PROFILE.json.\n' + text, encoding='utf-8')
    param = library/'Formats/PARAM/PARAM/PARAM.cs'
    text = param.read_text(encoding='utf-8-sig')
    marker = '            // Run some heuristics to detect nameless and headerless rows'
    guard = (
        '            // Modified for BB: empty PARAMs have no row header to inspect.\n'
        '            if (rowCount == 0)\n'
        '            {\n'
        '                Rows = new List<Row>();\n'
        '                DetectedSize = -1;\n'
        '                return;\n'
        '            }\n\n')
    param.write_text(replace_once(text, marker, guard + marker), encoding='utf-8')
    # Normalize only our generated source changes for reproducible snapshots.
    for path in (project, tpf, param, library/'Formats/DCX.cs',
                 library/'Formats/Morpheme/MorphemeBundle/MorphemeFileHeader.cs'):
        path.write_bytes(path.read_bytes().replace(b'\r\n', b'\n'))
    report = {
        'format': 'bb-upstream-souls-profile-v1',
        'upstream_revision': PIN,
        'upstream_license_sha256': LICENSE_SHA256,
        'changes': ['PC-only texture support; omit unreviewed Headerizer/SecretHeaderizer and DrSwizzler',
                    'Remove unused BouncyCastle imports and package',
                    'Target netstandard2.1; use encoding 8.0.0 and framework ValueTuple',
                    'Return an empty row list and unknown row size for zero-row PARAMs before row-header heuristics'],
        'scope': 'Library source profile only. Dependency sources, native runtimes and release verification are separate requirements.',
        'files': {p.relative_to(output).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in sorted(output.rglob('*')) if p.is_file()},
    }
    (output/'PROFILE.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    print(prepare(args.source, args.output))
