# Licensing scope

Original bb-archipelago code and documentation are available under the
[MIT License](LICENSE), except where a file carries a different notice.

Third-party code, dependencies, and separately distributed companion programs
retain their own licenses and copyright notices. The project license does not
relicense them or replace the obligations that apply to combined distributions.

The C# miners and writers read and write game formats with BBFormats
(`tools/bb_formats`), which is MIT-licensed like the rest of the project. It
was written clean-room from the specifications in `docs/SPEC-cleanroom-*.md`;
its provenance is recorded in `tools/bb_formats/PROVENANCE.md`. Builds link no
GPL code. Consult the licenses of the exact dependency versions included in a
release; this note is not a complete third-party license inventory.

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
