# Licensing scope

Original bb-archipelago code and documentation are available under the
[MIT License](LICENSE), except where a file carries a different notice.

Third-party code, dependencies, and separately distributed companion programs
retain their own licenses and copyright notices. The project license does not
relicense them or replace the obligations that apply to combined distributions.

In particular, the C# miners and writers reference
[SoulsFormatsNEXT](https://github.com/soulsmods/SoulsFormatsNEXT), which is
[GPL-3.0 licensed](https://github.com/soulsmods/SoulsFormatsNEXT#license).
The original source for these tools is offered under MIT; distributing builds
linked with SoulsFormatsNEXT must also satisfy its GPL requirements, including
the applicable license notices and corresponding source. A root MIT license
alone is not sufficient for those builds. Consult the licenses of the exact
dependency versions included in a release; this note is not a complete
third-party license inventory.

Native executables linked with SoulsFormatsNEXT are distributed as combined
works under GPLv3, without warranty. See [the GPL text](licenses/GPL-3.0.txt)
and [dependency provenance](licenses/SoulsFormatsNEXT-NOTICE.txt). Original
source files retain their MIT grant.

The revised native build pipeline builds from a snapshot and includes that
snapshot at `tools/source-native/`. Its `BUILD.txt` and `source-manifest.json`
record rebuilding instructions, source hashes, output hashes and publish
commands. Keep this source with the executables. This does not establish
correspondence to older executables or completeness of the separate client,
BBLauncher, Qt, or every transitive dependency's source and notices.

The native build profile now uses the GPL-bearing upstream revision
`f2192ec0de9ec81b975cc5e622481daad0945d67`, verified by
`packaging/prepare_souls_upstream.py`. It removes unused BouncyCastle and
unreviewed texture-conversion dependencies, restricts TPF to PC operations,
and fixes zero-row PARAM reading. `SoulsFormats-PROFILE.json` records these
modifications. This migration does not establish a license grant for additional
code in the older fork or repair previously built binaries retroactively.

For ZstdNet 1.4.5, native source packages also retain the separate MIT notice
from zstd's bundled libdivsufsort-lite under `licenses/zstd-1.4.5/`. The exact
upstream source revision and notice hash are recorded there. NuGet's wrapper
and zstd license files alone do not include this source-specific notice. This
supplement does not establish the provenance of the upstream native compiler.

The Windows Python builders also preserve the selected build environment's
CPython, PyInstaller (including its distribution exception), and Tk notices at
`licenses/python-runtime/`, with notice hashes and build-environment versions.
Pinned OpenSSL, zlib, and Tcl notices and their source commits are preserved
under `licenses/runtime/`. Collection verifies the selected runtime versions
and notice hashes; a changed dependency requires a new review. These copies
do not complete the audit of every embedded component or the Windows runtime.

App-local Microsoft VC runtime DLLs are copied without modification from the
installed Visual Studio 2022 x64 release-redist directory after signature
verification. Their source product, versions and hashes are recorded in
`licenses/microsoft-vc-runtime/provenance.json`. Microsoft's runtime terms and
the separate publisher redistribution terms apply to those files; the project's
MIT/GPL grants do not relicense them. See that directory's `NOTICE.txt`.

Bloodborne game code, assets, extracted scripts, text, and other third-party
material remain subject to their respective rights holders' rights. Their
presence in research inputs, fixtures, or generated files does not make them
MIT-licensed. The project grants only rights it holds in its original work.
