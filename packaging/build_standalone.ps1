[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$SoulsFormatsNextRoot,
    [string]$OutputRoot,
    [string]$PythonExecutable,
    # The release version from the tag: standalone-vX.Y.Z or
    # standalone-vX.Y.Z-rc.N (the bare X.Y.Z[-rc.N] is accepted too). Omit it
    # for a local build, which stays "dev": no standalone-version.json is
    # bundled, so tools/bb_standalone_app/version.py shows "dev".
    [string]$ReleaseVersion,
    [switch]$NoArchive
)

$ErrorActionPreference = "Stop"
$repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$allowedRoot = [IO.Path]::GetFullPath((Join-Path $repo "build"))
if (-not $OutputRoot) { $OutputRoot = $allowedRoot }
$resolvedOutput = [IO.Path]::GetFullPath($OutputRoot)
$allowedPrefix = $allowedRoot.TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
if (-not ($resolvedOutput + [IO.Path]::DirectorySeparatorChar).StartsWith(
    $allowedPrefix, [StringComparison]::OrdinalIgnoreCase
)) {
    throw "OutputRoot must be inside $allowedRoot"
}

# Archipelago tags are v* and are stamped by packaging/version_metadata.py; a
# standalone build refuses them, so the two products' versions cannot cross.
# packaging/standalone_version.py applies the same rule and is authoritative.
if ($ReleaseVersion -and
    $ReleaseVersion.Trim() -cnotmatch '^(standalone-v)?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(-rc\.[1-9]\d*)?$') {
    throw "ReleaseVersion must be standalone-vX.Y.Z or standalone-vX.Y.Z-rc.N (found '$ReleaseVersion')"
}

$soulsPin = "f2192ec0de9ec81b975cc5e622481daad0945d67"
$soulsRoot = [IO.Path]::GetFullPath($SoulsFormatsNextRoot)
$soulsProject = Join-Path $soulsRoot "SoulsFormats\SoulsFormats.csproj"
if (-not (Test-Path -LiteralPath $soulsProject -PathType Leaf)) {
    throw "SoulsFormatsNEXT project not found: $soulsProject"
}
$soulsHead = (& git -C $soulsRoot rev-parse HEAD 2>$null)
if ($LASTEXITCODE -ne 0 -or -not $soulsHead) {
    throw "SoulsFormatsNEXT must be a git checkout pinned to $soulsPin"
}
if ($soulsHead.Trim() -ne $soulsPin) {
    throw "SoulsFormatsNEXT is at $($soulsHead.Trim()), not pinned $soulsPin"
}

if ($PythonExecutable) {
    $python = [IO.Path]::GetFullPath($PythonExecutable)
    $pythonPrefix = @()
} else {
    $python = "py"
    $pythonPrefix = @("-3.12")
}
$pythonVersion = (& $python @pythonPrefix -c "import sys; print('.'.join(map(str, sys.version_info[:2])))")
if ($LASTEXITCODE -ne 0 -or $pythonVersion.Trim() -ne "3.12") {
    throw "Standalone packaging requires Python 3.12 (found $pythonVersion)"
}
& $python @pythonPrefix -m PyInstaller --version | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller is missing from the selected Python 3.12 environment"
}

$package = Join-Path $resolvedOutput "BloodborneStandaloneRandomizer"
$work = Join-Path $resolvedOutput "standalone-package-work"
$productVersion = "dev"
if ($ReleaseVersion) {
    $productVersion = $ReleaseVersion.Trim()
    if ($productVersion.StartsWith("standalone-v")) {
        $productVersion = $productVersion.Substring("standalone-v".Length)
    }
}
# packaging/finalize_standalone_package.py names the archive from the
# manifest's product_version; this is the same name, so a stale copy goes.
$archive = Join-Path $resolvedOutput "BloodborneStandaloneRandomizer-$productVersion-win-x64.zip"
foreach ($target in @($package, $work, $archive, "$archive.sha256")) {
    $full = [IO.Path]::GetFullPath($target)
    if (-not ($full + [IO.Path]::DirectorySeparatorChar).StartsWith(
        $allowedPrefix, [StringComparison]::OrdinalIgnoreCase
    )) {
        throw "Refusing to clean unexpected build path: $full"
    }
    if (Test-Path -LiteralPath $full) {
        Remove-Item -LiteralPath $full -Recurse -Force
    }
}
New-Item -ItemType Directory -Path $resolvedOutput -Force | Out-Null
New-Item -ItemType Directory -Path $work -Force | Out-Null

# Release stamping. standalone-version.json is the seam the app's window title
# and run log read (tools/bb_standalone_app/version.py); the version files are
# the Windows version resources of the two executables; the metadata also
# stamps the native writers, the manifest and the archive name.
$versionMetadata = $null
$versionRoot = Join-Path $work "version"
if ($ReleaseVersion) {
    & $python @pythonPrefix (Join-Path $repo "packaging\standalone_version.py") `
        --release-version $ReleaseVersion --output $versionRoot
    if ($LASTEXITCODE -ne 0) { throw "Standalone version metadata generation failed" }
    $versionMetadata = Get-Content -LiteralPath (Join-Path $versionRoot "version-metadata.json") -Raw |
        ConvertFrom-Json
    if ($versionMetadata.product_version -ne $productVersion) {
        throw "Version metadata says $($versionMetadata.product_version), expected $productVersion"
    }
}
$consoleVersionFile = Join-Path $versionRoot "console-version.txt"
$guiVersionFile = Join-Path $versionRoot "gui-version.txt"

$pyinstaller = @()
$pyinstaller += $pythonPrefix
$pyinstaller += @(
    (Join-Path $PSScriptRoot 'run_pyinstaller.py'), "--noconfirm", "--clean", "--console", "--onedir",
    "--name", "BloodborneRandomizer",
    "--paths", $repo,
    # Include receiving arena contracts loaded through importlib.
    "--collect-submodules", "tools.bb_enemizer",
    "--hidden-import", "tools.bbhost_compat",
    "--distpath", (Join-Path $work "dist"),
    "--workpath", (Join-Path $work "pyi-work"),
    "--specpath", (Join-Path $work "spec"),
    "--exclude-module", "BaseClasses",
    "--exclude-module", "Options",
    "--exclude-module", "worlds.AutoWorld",
    "--exclude-module", "worlds.Files",
    "--exclude-module", "worlds.LauncherComponents",
    "--exclude-module", "worlds.bloodborne.client",
    "--exclude-module", "bb_launcher",
    "--exclude-module", "CommonClient",
    "--exclude-module", "MultiServer",
    "--exclude-module", "NetUtils",
    "--add-data", "$(Join-Path $repo 'tools\bb_standalone\award_targets.json');tools\bb_standalone",
    "--add-data", "$(Join-Path $repo 'research\enemizer\enemy_tags.json');research\enemizer",
    "--add-data", "$(Join-Path $repo 'research\enemizer\slot_policy.json');research\enemizer"
)
$worldData = Get-ChildItem -LiteralPath (Join-Path $repo "worlds\bloodborne") -File |
    Where-Object { $_.Extension -in ".tsv", ".json" } |
    Sort-Object Name
if ($worldData.Count -lt 2) { throw "No Bloodborne standalone world data found" }
foreach ($file in $worldData) {
    $pyinstaller += @("--add-data", "$($file.FullName);worlds\bloodborne")
}
# Ship reference patches and validation metadata, never the legacy script catalog.
$bossData = @(Get-ChildItem -LiteralPath (Join-Path $repo "tools\bb_enemizer") -Filter "*.json" -File |
    Where-Object { $_.Name -ne "native_event_catalog.json" } |
    Sort-Object Name)
foreach ($required in @("native_routes_base.json", "native_routes_update.json", "native_plan_templates.json")) {
    if (-not ($bossData.Name -contains $required)) { throw "Boss shuffle patch resource not found: $required" }
}
foreach ($file in $bossData) {
    $pyinstaller += @("--add-data", "$($file.FullName);tools\bb_enemizer")
}
# Expanded enemy coverage reads these release tranches at build time; boss
# shuffle with expanded coverage also reads the scripted tranche.
foreach ($tranche in @("contracts", "spawns", "chara", "wakeup", "scripted")) {
    $pyinstaller += @(
        "--add-data", "$(Join-Path $repo "research\enemizer\release_$tranche.json");research\enemizer"
    )
}
if ($versionMetadata) {
    # "." is the onedir contents directory (_internal), i.e. sys._MEIPASS,
    # where tools/bb_standalone_app/version.py looks for the stamp.
    $pyinstaller += @(
        "--version-file", $consoleVersionFile,
        "--add-data", "$(Join-Path $versionRoot 'standalone-version.json');."
    )
}
$pyinstaller += (Join-Path $repo "packaging\standalone_entry.py")

# PyInstaller logs to stderr. When the caller redirects output, Windows
# PowerShell 5.1 turns each stderr line into an error record that
# $ErrorActionPreference = "Stop" makes fatal, so these calls are judged by
# their exit code alone.
function Invoke-LoggingNative([scriptblock]$Command) {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try { & $Command } finally { $ErrorActionPreference = $previous }
}

Invoke-LoggingNative { & $python @pyinstaller }
if ($LASTEXITCODE -ne 0) { throw "PyInstaller standalone build failed" }

# Freeze the same entry point again with the windowed bootloader, then place
# that executable beside the console one so both share one onedir runtime:
# double-clicking opens the desktop app without a console window, while the
# console executable keeps build/export/verify scriptable.
$guiName = "BloodborneRandomizerGUI"
$consoleDist = Join-Path $work "dist"
$guiDist = Join-Path $work "dist-gui"
$guiPyinstaller = @($pyinstaller | ForEach-Object {
    if ($_ -ceq "--console") { "--windowed" }
    elseif ($_ -ceq "BloodborneRandomizer") { $guiName }
    elseif ($_ -eq $consoleDist) { $guiDist }
    elseif ($_ -eq (Join-Path $work "pyi-work")) { Join-Path $work "pyi-work-gui" }
    elseif ($_ -eq (Join-Path $work "spec")) { Join-Path $work "spec-gui" }
    elseif ($_ -eq $consoleVersionFile) { $guiVersionFile }
    else { $_ }
})
if (-not ($guiPyinstaller -contains "--windowed") -or -not ($guiPyinstaller -contains $guiDist)) {
    throw "Could not derive the windowed PyInstaller arguments"
}
if ($versionMetadata -and -not ($guiPyinstaller -contains $guiVersionFile)) {
    throw "Could not derive the windowed version resource"
}
Invoke-LoggingNative { & $python @guiPyinstaller }
if ($LASTEXITCODE -ne 0) { throw "PyInstaller windowed standalone build failed" }
& $python @pythonPrefix (Join-Path $repo "packaging\merge_windowed_twin.py") `
    --console-dist (Join-Path $consoleDist "BloodborneRandomizer") `
    --windowed-dist (Join-Path $guiDist $guiName) `
    --executable "$guiName.exe"
if ($LASTEXITCODE -ne 0) { throw "Windowed executable does not share the console runtime" }

$nativeRoot = Join-Path $work "native"
New-Item -ItemType Directory -Path $nativeRoot -Force | Out-Null
$nativeSource = Join-Path $work "source-native"
& $python @pythonPrefix (Join-Path $PSScriptRoot 'native_source.py') snapshot --souls-root $soulsRoot --output $nativeSource
if ($LASTEXITCODE -ne 0) { throw "Native source snapshot failed" }
& (Join-Path $PSScriptRoot 'build_native_dependencies.ps1') -SourceDirectory $nativeSource -WorkDirectory (Join-Path $work 'compression-dependencies') -PythonExecutable $python -PythonPrefix $pythonPrefix
$buildSoulsRoot = Join-Path $nativeSource 'SoulsFormatsNEXT'
$projects = @(
    @{
        Project = "tools\bb_suppression_writer\BBSuppressionWriter.csproj"
        BuiltName = "BBSuppressionWriter.exe"
        PackageName = "BBStandaloneItemWriter.exe"
    },
    @{
        Project = "tools\bb_enemizer_writer\BBEnemizerWriter.csproj"
        BuiltName = "BBEnemizerWriter.exe"
        PackageName = "BBStandaloneEnemyWriter.exe"
    }
)
foreach ($item in $projects) {
    $project = Join-Path $nativeSource $item.Project
    $publish = Join-Path $nativeRoot ([IO.Path]::GetFileNameWithoutExtension($item.PackageName))
    # Version resources follow the Archipelago launcher package: the release
    # version as ProductVersion, its four-part numeric form as FileVersion.
    $versionProperties = @()
    if ($versionMetadata) {
        $tuple = @($versionMetadata.file_version_tuple)
        $description = $versionMetadata.native_writers.($item.PackageName).description
        if (-not $description) { throw "No version description for $($item.PackageName)" }
        $versionProperties = @(
            "-p:Version=$($versionMetadata.product_version)",
            "-p:FileVersion=$($versionMetadata.file_version)",
            "-p:AssemblyVersion=$($tuple[0]).$($tuple[1]).$($tuple[2]).0",
            "-p:InformationalVersion=$($versionMetadata.product_version)",
            "-p:IncludeSourceRevisionInInformationalVersion=false",
            "-p:Product=$($versionMetadata.product_name)",
            "-p:Company=$($versionMetadata.publisher)",
            "-p:Copyright=$($versionMetadata.copyright)",
            "-p:AssemblyTitle=$description",
            "-p:Description=$description"
        )
    }
    $publishArgs = @('publish', $project, '-c', 'Release', '-r', 'win-x64', '--self-contained', 'true',
        '-p:PublishSingleFile=true', '-p:IncludeNativeLibrariesForSelfExtract=true',
        '-p:DebugType=None', '-p:DebugSymbols=false') + $versionProperties + @(
        "-p:SoulsFormatsNextRoot=$buildSoulsRoot", '-o', $publish, '-v:minimal')
    & dotnet @publishArgs
    if ($LASTEXITCODE -ne 0) { throw "Native publish failed: $project" }
    $built = Join-Path $publish $item.BuiltName
    if (-not (Test-Path -LiteralPath $built -PathType Leaf)) {
        throw "Native publish did not produce $($item.BuiltName)"
    }
    $item.PublishCommand = ConvertTo-Json -InputObject (@('dotnet') + $publishArgs) -Compress
}

Copy-Item -LiteralPath (Join-Path $work "dist\BloodborneRandomizer") `
    -Destination $package -Recurse
$tools = Join-Path $package "tools"
New-Item -ItemType Directory -Path $tools -Force | Out-Null
foreach ($item in $projects) {
    $publish = Join-Path $nativeRoot ([IO.Path]::GetFileNameWithoutExtension($item.PackageName))
    Copy-Item -LiteralPath (Join-Path $publish $item.BuiltName) `
        -Destination (Join-Path $tools $item.PackageName)
    & $python @pythonPrefix (Join-Path $PSScriptRoot 'native_source.py') record --source $nativeSource --binary (Join-Path $tools $item.PackageName) --command $item.PublishCommand
    if ($LASTEXITCODE -ne 0) { throw "Native source receipt failed" }
}
& $python @pythonPrefix (Join-Path $PSScriptRoot 'native_source.py') export --source $nativeSource --output (Join-Path $tools 'source-native')
if ($LASTEXITCODE -ne 0) { throw "Native source export failed" }
Copy-Item -LiteralPath (Join-Path $repo 'licenses') -Destination (Join-Path $package 'licenses') -Recurse
& $python @pythonPrefix (Join-Path $PSScriptRoot 'python_runtime_notices.py') --package $package
if ($LASTEXITCODE -ne 0) { throw "Python runtime notice collection failed" }
& (Join-Path $PSScriptRoot 'copy_vc_runtime.ps1') -PackageRoot $package
Copy-Item -LiteralPath (Join-Path $repo "packaging\STANDALONE-README.txt") `
    -Destination (Join-Path $package "README.txt")
# The native writers link SoulsFormatsNEXT (GPL-3.0): ship the project license
# and its licensing scope note, as the Archipelago package does, plus the
# player-facing changelog.
Copy-Item -LiteralPath (Join-Path $repo "docs\BBHOST-COMPOSITION.md") `
    -Destination (Join-Path $package "BBHOST-COMPOSITION.md")
Copy-Item -LiteralPath (Join-Path $repo "packaging\bbhost-070c4d-offline-composition.patch") `
    -Destination (Join-Path $package "bbhost-offline-composition.patch")
Copy-Item -LiteralPath (Join-Path $repo "LICENSE") -Destination (Join-Path $package "LICENSE.txt")
Copy-Item -LiteralPath (Join-Path $repo "LICENSING.md") -Destination (Join-Path $package "LICENSING.md")
Copy-Item -LiteralPath (Join-Path $repo "docs\STANDALONE-CHANGELOG.md") `
    -Destination (Join-Path $package "CHANGELOG.md")

$forbidden = Get-ChildItem -LiteralPath $package -File -Recurse | Where-Object {
    $relative = $_.FullName.Substring($package.Length + 1).Replace("\", "/")
    ($_.Extension -eq ".apworld") -or
    ($relative -match "(^|/)(BaseClasses|Options|CommonClient|MultiServer|NetUtils)(\.|/)") -or
    ($relative -match "bb-ap-client|ArchipelagoServer|worlds/bloodborne/client")
}
if ($forbidden.Count) {
    throw "Standalone package contains forbidden network runtime files: $($forbidden.FullName -join ', ')"
}

# Public packages must not carry original game archives, scripts or input databases.
$rawGameData = Get-ChildItem -LiteralPath $package -File -Recurse | Where-Object {
    $relative = $_.FullName.Substring($package.Length + 1).Replace("\", "/")
    ($_.Name -match "^bb_inputs|\.(db|sqlite|sqlite3)$") -or
    ($_.Name -match "\.dcx$|\.emevd|\.(msb|parambnd|paramdefbnd|luabnd|talkesdbnd|esdbnd|esd|msgbnd|fmg|bnd|bhd|bdt|tpf|flver|hkx|ffx|ffxbnd|chrbnd|anibnd|objbnd|partsbnd|param|paramdef|sl2)$") -or
    ($_.Name -match "^[A-Za-z]+Param\.csv$|^msb_[a-z]+\.tsv$") -or
    ($relative -match "(^|/)research/" -and $relative -notmatch "(^|/)research/enemizer/[^/]+\.(json|tsv)$")
}
if ($rawGameData.Count) {
    throw "Standalone package contains raw or extracted game data: $($rawGameData.FullName -join ', ')"
}
& $python @pythonPrefix (Join-Path $repo "packaging\distribution_audit.py") $package
if ($LASTEXITCODE -ne 0) { throw "Standalone distribution data audit failed" }

$revision = (& git -C $repo rev-parse HEAD).Trim()
$dirty = -not [string]::IsNullOrWhiteSpace(
    (& git -C $repo status --porcelain | Out-String)
)
$records = Get-ChildItem -LiteralPath $package -File -Recurse |
    Sort-Object FullName |
    ForEach-Object {
        [ordered]@{
            path = $_.FullName.Substring($package.Length + 1).Replace("\", "/")
            size = $_.Length
            sha256 = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        }
    }
$manifest = [ordered]@{
    format = "bb-standalone-package-v1"
    platform = "win-x64"
    product_version = $productVersion
    version = $versionMetadata
    revision = $revision
    dirty_worktree = $dirty
    souls_formats_next = $soulsPin
    includes_player_game_files = $false
    includes_archipelago_runtime = $false
    includes_pinned_research_bundle = $false
    includes_raw_game_data = $false
    includes_decompiled_event_scripts = $false
    original_inputs = "read from the player's installation at build time"
    gameplay_tested = $false
    boss_shuffle_gameplay_tested = $false
    files = @($records)
}
$manifestJson = $manifest | ConvertTo-Json -Depth 8
[IO.File]::WriteAllText(
    (Join-Path $package "package-manifest.json"),
    $manifestJson + [Environment]::NewLine,
    [Text.UTF8Encoding]::new($false)
)

# A release passes -NoArchive, Authenticode-signs the first-party executables,
# then runs packaging/finalize_standalone_package.py itself with --signed for
# each, so the manifest and the archive carry the signed bytes. An unsigned
# build finalizes here: the same manifest refresh (nothing may have changed
# since the hashes above), the archive and its .sha256 file.
if (-not $NoArchive) {
    & $python @pythonPrefix (Join-Path $repo "packaging\finalize_standalone_package.py") `
        --package $package --output-dir $resolvedOutput
    if ($LASTEXITCODE -ne 0) { throw "Standalone package finalize failed" }
    if (-not (Test-Path -LiteralPath $archive -PathType Leaf)) {
        throw "Finalize did not produce $archive"
    }
    Write-Host "Created $archive"
}
Write-Host "Created $package"
