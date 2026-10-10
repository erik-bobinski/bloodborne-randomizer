# Bloodborne compression dependency source builds

These scripts adapt the reviewed Elden Ring helper build recipes for Bloodborne.
Both Windows package builders invoke these through
`packaging/build_native_dependencies.ps1` before publishing native writers.
The shared step requires source acquisition, compilation, isolated publish
acceptance and source-integrity verification to succeed. Hosted CI and complete
release acceptance are still outstanding; this is not release approval.

`collect_sources.py` fetches immutable ZstdNet 1.4.5 and zstd 1.4.5 revisions,
checks pinned archive and file inventories, and preserves source and notices.
The ZstdNet snapshot omits its precompiled native DLLs.

`build_zstd.py` builds Windows x64 zstd using MSVC 14.44.35207 and Windows SDK
10.0.26100.0, records compiler inputs/imports, preserves compiled-source notices,
and exercises 12 compression round trips. `build_zstdnet.py` builds the unchanged
managed source for netstandard2.1 and exercises 17 managed smoke cases against
that native DLL. Its acceptance test uses the pinned .NET 10.0.401 SDK.

Before publishing a fresh `packaging/native_source.py snapshot`, run:

```powershell
py -3.12 tools/native_dependencies/collect_sources.py --fetch --downloads ./dependency-downloads --output ./dependency-sources
py -3.12 tools/native_dependencies/integrate.py --source ./source-native --sources ./dependency-sources --work ./dependency-build --visual-studio 'C:/Program Files/Microsoft Visual Studio/2022/Community' --windows-sdk 'C:/Program Files (x86)/Windows Kits/10'
```

All output directories must be new. Integration replaces the ZstdNet NuGet
reference with the included source project. It includes the source archives,
recipes, build receipts, zstd notices, and signed VC runtime plus its terms.
Publish and record the writers only after integration; the source manifest
then covers the dependency inputs as well. An integration failure invalidates
that candidate; start with a new snapshot after correcting the cause.

Run `test_publish.py --source ./source-native --work ./publish-acceptance` before
using this profile in a release. It checks both self-contained apphost and
single-file builds with a restricted PATH and isolated output. The single-file
case copies only the executable, matching the standalone packager. Both modes
must pass 17 synthetic compression checks and load the recorded native DLL.
The source project's native payload uses root-level publish links so the
single-file runtime can locate it after extraction; an `x64` publish link fails
this test even though an ordinary apphost build works.

To rebuild native dependencies from an exported source package, run the
included `build_zstd.py` with `--sources ./dependency-sources`, a new `--work`
directory, and the same `--visual-studio` and `--windows-sdk` arguments. Then
run `build_zstdnet.py --sources ./dependency-sources --native-build` pointing
to that native build directory, with another new `--work` directory. Replace
`dependencies/ZstdNet/ZstdNet/build/x64/libzstd.dll` with the rebuilt native DLL
before republishing the writers. Changes intentionally invalidate the old
source/binary receipt; retain fresh provenance for the new build.

The separate .NET runtime source audit, complete release packaging, Linux
builds, and gameplay acceptance remain outstanding. These Windows builds do
not establish compliance of other dependencies, game inputs, or old releases.

## .NET runtime source identity

`runtime-source-pin.json` records the .NET 9.0.20 win-x64 runtime package used
by the current writer builds. Its nuspec and version file both identify runtime
commit `3879076d9a06ce098d37c3882fb1845a6627335b`.
Download the ZIP for that exact commit from the `dotnet/runtime` GitHub archive,
then run `runtime_source.py --download <zip> --output <new-source-zip>`.
The recipe checks the reviewed download hash, restores 280 archive-converted
line endings, and verifies the complete original Git tree and output hash.
Every source byte and file mode must match; this does not accept an approximate
release-tag checkout. The Windows build step now includes this archive under
`source-native/runtime-source` using `runtime_distribution.py`; native recording
rejects a different runtime version or NuGet package hash. The distribution
scanner permits only this exact reviewed source ZIP despite its upstream test
databases and symlink. Runtime rebuilding and full package validation after
this integration remain pending.
