"""Collect original notices and source packages for the Linux frozen runtime."""
import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import io
import urllib.request
import xml.etree.ElementTree as ET
import zipfile


def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def check(*args): return subprocess.check_output(args,text=True).strip()



def prepare_sqlite_sources(target):
    """Keep SQLite build source without unrelated website or fuzz databases."""
    website=target/'sqlite3_3.45.1.orig-www.tar.xz'
    original=target/'sqlite3_3.45.1.orig.tar.xz'
    if not website.is_file() or not original.is_file():
        raise ValueError('SQLite 3.45.1 source profile changed; review required')
    changes=[]
    changes.append({'original_archive':website.name,'original_sha256':sha(website),
                    'action':'Omit generated SQLite website; unused to build runtime library'})
    website.unlink()
    prepared=target/'sqlite3_3.45.1.build-source.tar.xz'
    removed=[]
    expected={f'sqlite3-3.45.1/test/fuzzdata{i}.db' for i in range(1,9)}
    expected.update({'sqlite3-3.45.1/test/sessionfuzz-data1.db',
                     'sqlite3-3.45.1/test/dbfuzz2-seed1.db'})
    with tarfile.open(original,'r:xz') as source, tarfile.open(prepared,'w:xz') as output:
        for member in source:
            stream=source.extractfile(member) if member.isfile() else None
            if member.name in expected:
                raw=stream.read()
                if not raw.startswith(b'SQLite format 3\x00'):
                    raise ValueError('SQLite fixture content changed: '+member.name)
                removed.append({'path':member.name,'bytes':len(raw),
                                'sha256':hashlib.sha256(raw).hexdigest()})
                continue
            output.addfile(member,stream)
    if {row['path'] for row in removed}!=expected:
        raise ValueError('SQLite fixture population changed; review required')
    changes.append({'original_archive':original.name,'original_sha256':sha(original),
                    'prepared_archive':prepared.name,'prepared_sha256':sha(prepared),
                    'removed_members':removed,'action':'Omit database-only fuzz fixtures; retain all code, build scripts and notices'})
    original.unlink()
    (target/'SOURCE-PREPARATION.json').write_text(json.dumps(changes,indent=2)+'\n')
    (target/'SOURCE-PREPARATION.txt').write_text(
        'SQLite build-source archive omits only the database fuzz fixtures listed in SOURCE-PREPARATION.json.\n'
        'Its code, build scripts and notices are unchanged. Generated website source is omitted.\n'
        'Original signed Debian metadata is retained for source identity; its archive filenames/hashes refer to the original upstream files.\n')
    return changes


def collect(package):
    target=package/'source-linux-runtime'; target.mkdir(exist_ok=True)
    notices=package/'licenses/linux-runtime'; notices.mkdir(parents=True,exist_ok=True)
    records=[]; packages={}
    for binary in (package/'_internal').rglob('*'):
        if not binary.is_file() or binary.read_bytes()[:4] != b'\x7fELF': continue
        # Python extension modules keep their installation-relative paths.
        matches=[]
        for root in (Path('/usr/lib'),Path('/lib')):
            for p in root.rglob(binary.name):
                if p.is_file() and sha(p)==sha(binary): matches.append(p)
            if matches: break
        if not matches: raise ValueError('No system-package provenance: '+str(binary))
        owner=None
        for p in matches:
            result=subprocess.run(['dpkg-query','-S',str(p)],capture_output=True,text=True)
            if result.returncode==0:
                owner=result.stdout.split(': /',1)[0].splitlines()[0]; break
        if not owner: raise ValueError('No dpkg owner: '+str(binary))
        info=check('dpkg-query','-W','-f=${binary:Package}\t${Version}\t${source:Package}\t${source:Version}',owner).split('\t')
        packages[info[0]]=info
        records.append({'path':binary.relative_to(package).as_posix(),'sha256':sha(binary),'package':info[0]})
    sources=set()
    for name,version,source,sourceversion in packages.values():
        copyright=Path('/usr/share/doc')/name.split(':')[0]/'copyright'
        if not copyright.is_file(): raise ValueError('Missing original copyright: '+name)
        shutil.copyfile(copyright,notices/(name.replace(':','_')+'-copyright.txt'))
        sources.add((source,sourceversion))
    shutil.copytree('/usr/share/common-licenses',notices/'common-licenses',dirs_exist_ok=True)
    apt=Path('/etc/apt/sources.list.d/ubuntu.sources')
    content=apt.read_text().replace('Types: deb\n','Types: deb deb-src\n')
    apt.write_text(content)
    subprocess.run(['apt-get','update'],check=True)
    for source,version in sorted(sources):
        subprocess.run(['apt-get','source','--download-only',source+'='+version],cwd=target,check=True)
    pyinstaller=importlib.metadata.distribution('pyinstaller')
    copying=[pyinstaller.locate_file(p) for p in pyinstaller.files if str(p).endswith('licenses/COPYING.txt')]
    if len(copying)!=1: raise ValueError('Missing PyInstaller exception')
    shutil.copyfile(copying[0],notices/'PyInstaller-COPYING.txt')
    with urllib.request.urlopen('https://pypi.org/pypi/pyinstaller/'+pyinstaller.version+'/json') as response:
        release=json.load(response)
    source=next(x for x in release['urls'] if x['packagetype']=='sdist')
    with urllib.request.urlopen(source['url']) as response:
        raw=response.read()
    if hashlib.sha256(raw).hexdigest()!=source['digests']['sha256']:
        raise ValueError('PyInstaller source hash mismatch')
    (target/source['filename']).write_bytes(raw)
    # Runtime package identity is checked against the exact source revision
    # already included with the native writers.
    runtime=Path('/root/.nuget/packages/microsoft.netcore.app.runtime.linux-x64/9.0.20')
    nuspec=next(runtime.glob('*.nuspec'))
    root=ET.parse(nuspec).getroot()
    repo=next(x for x in root.iter() if x.tag.endswith('repository'))
    expected='3879076d9a06ce098d37c3882fb1845a6627335b'
    if repo.get('commit')!=expected: raise ValueError('Linux .NET source revision mismatch')
    native=package/'tools/source-native'
    linuxdep=native/'linux-dependency-packages'; linuxdep.mkdir(exist_ok=True)
    for ident in ('microsoft.netcore.app.runtime.linux-x64/9.0.20','system.text.encoding.codepages/8.0.0'):
        dep=Path('/root/.nuget/packages')/ident
        for p in dep.glob('*.nupkg'):
            shutil.copyfile(p,linuxdep/p.name)
            with zipfile.ZipFile(p) as z:
                for name in z.namelist():
                    if 'license' in name.lower() or 'third-party-notices' in name.lower():
                        dest=notices/(dep.parent.name+'-'+Path(name).name)
                        dest.write_bytes(z.read(name))
    source_changes=prepare_sqlite_sources(target)
    (target/'provenance.json').write_text(json.dumps({'format':'bb-linux-runtime-sources-v1',
        'binaries':records,'packages':packages,'source_packages':sorted(sources),
        'dotnet_revision':expected,'dotnet_runtime':'9.0.20','distribution_source_changes':source_changes,
        'files':{p.name:sha(p) for p in target.iterdir() if p.is_file()}},indent=2)+'\n')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('package',type=Path)
    collect(p.parse_args().package.resolve())
