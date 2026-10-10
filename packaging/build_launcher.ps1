[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$SoulsFormatsNextRoot,
    [string]$ClientPath,
    [string]$ClientMaterials,
    [string]$PythonExecutable = "python",
    [string]$ClientRef,
    [string]$OutputRoot,
    [string]$SuppressionBuild,
    [string]$ReleaseVersion,
    [string]$ApworldPath,
    [switch]$SkipClient,
    [switch]$SkipApworld,
    [switch]$NoArchive
)

$ErrorActionPreference = "Stop"
$repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$allowedRoot = [IO.Path]::GetFullPath((Join-Path $repo "build"))
if (-not $OutputRoot) {
    $OutputRoot = $allowedRoot
}
$resolvedOutput = [IO.Path]::GetFullPath($OutputRoot)
$allowedPrefix = $allowedRoot.TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
if (-not ($resolvedOutput + [IO.Path]::DirectorySeparatorChar).StartsWith($allowedPrefix, [StringComparison]::OrdinalIgnoreCase)) {
    throw "OutputRoot must be inside $allowedRoot"
}

$soulsRoot = [IO.Path]::GetFullPath($SoulsFormatsNextRoot)
$soulsProject = Join-Path $soulsRoot "SoulsFormats\SoulsFormats.csproj"
if (-not (Test-Path -LiteralPath $soulsProject -PathType Leaf)) {
    throw "SoulsFormatsNEXT project not found: $soulsProject"
}
if (-not $SkipClient) {
    if (-not $ClientPath -or -not (Test-Path -LiteralPath $ClientPath -PathType Leaf)) {
        throw "Provide -ClientPath for a release package, or use -SkipClient for a tools-only CI artifact."
    }
    if (-not $ClientMaterials -or -not $ClientRef) {
        throw 'A client source/notice bundle and ClientRef are required. Run packaging/build_client_materials.py.'
    }
    & $PythonExecutable (Join-Path $PSScriptRoot 'client_dependency_bundle.py') --verify $ClientMaterials --binary $ClientPath --revision $ClientRef
    if ($LASTEXITCODE -ne 0) { throw 'Client source/notice verification failed.' }
}

$package = Join-Path $resolvedOutput "BloodborneAPLauncher"
$work = Join-Path $resolvedOutput "launcher-package-work"

# A running launcher locks its bundled DLLs; deleting the old package then
# fails with a bare access-denied. Name the culprit process instead.
$running = @(Get-Process | Where-Object {
    try {
        $_.Path -and $_.Path.StartsWith($package, [StringComparison]::OrdinalIgnoreCase)
    } catch {
        $false
    }
})
if ($running.Count) {
    $names = ($running | ForEach-Object { "$($_.Name) (pid $($_.Id))" }) -join ", "
    throw "Cannot rebuild the package while it is running: $names. Close the launcher and re-run."
}

foreach ($target in @($package, $work)) {
    $full = [IO.Path]::GetFullPath($target)
    if (-not ($full + [IO.Path]::DirectorySeparatorChar).StartsWith($allowedPrefix, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to clean unexpected build path: $full"
    }
    if (Test-Path -LiteralPath $full) {
        try {
            Remove-Item -LiteralPath $full -Recurse -Force
        } catch [UnauthorizedAccessException] {
            throw "A file under $full is locked by another process (often a still-running launcher or a shell/console sitting in that directory). Close it and re-run. $($_.Exception.Message)"
        }
    }
}
New-Item -ItemType Directory -Path $resolvedOutput -Force | Out-Null
New-Item -ItemType Directory -Path $work -Force | Out-Null
New-Item -ItemType Directory -Path (Join-Path $work "spec") -Force | Out-Null

$worldMetadata = Get-Content -LiteralPath (Join-Path $repo "worlds\bloodborne\archipelago.json") -Raw | ConvertFrom-Json
if (-not $ReleaseVersion) {
    $ReleaseVersion = "$($worldMetadata.world_version)-dev.0"
}
$versionRoot = Join-Path $work "version"
& $PythonExecutable (Join-Path $repo "packaging\version_metadata.py") `
    --release-version $ReleaseVersion --output $versionRoot
if ($LASTEXITCODE -ne 0) { throw "Windows version metadata generation failed." }
$versionMetadata = Get-Content -LiteralPath (Join-Path $versionRoot "version-metadata.json") -Raw | ConvertFrom-Json
$runtimeVersion = [string]$worldMetadata.world_version
$releaseRuntimeVersion = @($versionMetadata.file_version_tuple)[0..2] -join "."
if ($releaseRuntimeVersion -ne $runtimeVersion) {
    throw "Release version $ReleaseVersion does not match world runtime version $runtimeVersion."
}

$pyinstaller = @(
    (Join-Path $PSScriptRoot 'run_pyinstaller.py'), "--noconfirm", "--clean", "--paths", $repo,
    # Receiving arena contracts are loaded dynamically by stable_arena_adapter.
    "--collect-submodules", "tools.bb_enemizer",
    "--workpath", (Join-Path $work "pyi-work"),
    "--specpath", (Join-Path $work "spec")
)
# Every data file the apworld loads through importlib.resources ships with
# the launcher. Enumerating the directory instead of naming files means a new
# table cannot be forgotten (beta 1 shipped without attire_additions.tsv and
# every seed build failed at launch).
$worldData = @(
    Get-ChildItem -LiteralPath (Join-Path $repo "worlds\bloodborne") -File |
        Where-Object { $_.Extension -in ".tsv", ".json" } |
        ForEach-Object { "--add-data"; "$($_.FullName);worlds\bloodborne" }
)
if ($worldData.Count -lt 2) { throw "No apworld data files found to bundle." }
$bossData = @(Get-ChildItem -LiteralPath (Join-Path $repo 'tools/bb_enemizer') -Filter '*.json' -File |
    Where-Object { $_.Name -ne 'native_event_catalog.json' } |
    ForEach-Object { '--add-data'; "$($_.FullName);tools/bb_enemizer" })
& $PythonExecutable @pyinstaller --windowed --onedir --name BloodborneAPLauncher `
    --distpath (Join-Path $work "launcher-dist") `
    --version-file (Join-Path $versionRoot "launcher-version.txt") `
    --add-data "$(Join-Path $versionRoot 'version-metadata.json');." `
    --add-data "$(Join-Path $repo 'tools/suppression_plan_template.json');tools" `
    --add-data "$(Join-Path $repo 'research\enemizer\enemy_tags.json');research\enemizer" `
    --add-data "$(Join-Path $repo 'research\enemizer\slot_policy.json');research\enemizer" `
    --add-data "$(Join-Path $repo 'research\enemizer\release_contracts.json');research\enemizer" `
    --add-data "$(Join-Path $repo 'research\enemizer\release_spawns.json');research\enemizer" `
    --add-data "$(Join-Path $repo 'research\enemizer\release_chara.json');research\enemizer" `
    --add-data "$(Join-Path $repo 'research\enemizer\release_wakeup.json');research\enemizer" `
    --add-data "$(Join-Path $repo 'research\enemizer\release_scripted.json');research\enemizer" `
    @worldData @bossData `
    (Join-Path $repo "packaging\launcher_entry.py")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller launcher build failed." }

& $PythonExecutable @pyinstaller --console --onedir --name BBEnemizerPlanner `
    --distpath (Join-Path $work "planner-dist") `
    --version-file (Join-Path $versionRoot "planner-version.txt") `
    (Join-Path $repo "packaging\enemizer_planner_entry.py")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller planner build failed." }

& $PythonExecutable @pyinstaller --console --onedir --name BBBossEncounterBuilder `
    --distpath (Join-Path $work "boss-dist") `
    --version-file (Join-Path $versionRoot "planner-version.txt") `
    @worldData @bossData `
    (Join-Path $repo "packaging\boss_encounter_entry.py")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller boss encounter builder failed." }

$native = Join-Path $work "native"
New-Item -ItemType Directory -Path $native -Force | Out-Null
$nativeSource = Join-Path $work 'source-native'
& $PythonExecutable (Join-Path $PSScriptRoot 'native_source.py') snapshot --souls-root $soulsRoot --output $nativeSource
if ($LASTEXITCODE -ne 0) { throw 'Native source snapshot failed.' }
& (Join-Path $PSScriptRoot 'build_native_dependencies.ps1') -SourceDirectory $nativeSource -WorkDirectory (Join-Path $work 'compression-dependencies') -PythonExecutable $PythonExecutable
$buildSoulsRoot = Join-Path $nativeSource 'SoulsFormatsNEXT'
$projects = @(
    @{ Project = "tools\bb_enemizer_writer\BBEnemizerWriter.csproj"; Name = "BBEnemizerWriter.exe"; Description = "Bloodborne Enemy Map Writer" },
    @{ Project = "tools\bb_suppression_writer\BBSuppressionWriter.csproj"; Name = "BBSuppressionWriter.exe"; Description = "Bloodborne Vanilla Award Suppression Writer" },
    @{ Project = "tools\bb_toast_writer\BBToastWriter.csproj"; Name = "BBToastWriter.exe"; Description = "Bloodborne Pickup Toast Writer" },
    @{ Project = "tools\bb_event_writer\BBEventWriter.csproj"; Name = "BBEventWriter.exe"; Description = "Bloodborne Event Overlay Writer" },
    @{ Project = "tools\msbb_miner\MSBBMiner.csproj"; Name = "MSBBMiner.exe"; Description = "Bloodborne Map Inventory Miner" }
)
foreach ($item in $projects) {
    $project = Join-Path $nativeSource $item.Project
    $publish = Join-Path $native ([IO.Path]::GetFileNameWithoutExtension($item.Name))
    $publishArguments = @(
        'publish', $project, '-c', 'Release', '-r', 'win-x64', '--self-contained', 'true',
        '-p:PublishSingleFile=true', '-p:IncludeNativeLibrariesForSelfExtract=true',
        "-p:Version=$($versionMetadata.product_version)",
        "-p:FileVersion=$($versionMetadata.file_version)",
        "-p:AssemblyVersion=$($versionMetadata.file_version_tuple[0]).$($versionMetadata.file_version_tuple[1]).$($versionMetadata.file_version_tuple[2]).0",
        "-p:InformationalVersion=$($versionMetadata.product_version)",
        '-p:IncludeSourceRevisionInInformationalVersion=false',
        "-p:Product=$($versionMetadata.product_name)", "-p:Company=$($versionMetadata.publisher)",
        "-p:Copyright=$($versionMetadata.copyright)",
        "-p:AssemblyTitle=$($item.Description)", "-p:Description=$($item.Description)",
        "-p:SoulsFormatsNextRoot=$buildSoulsRoot", '-o', $publish, '-v:minimal'
    )
    & dotnet @publishArguments
    if ($LASTEXITCODE -ne 0) { throw "Native publish failed: $project" }
    $item.PublishCommand = ConvertTo-Json -InputObject (@('dotnet') + $publishArguments) -Compress
    if (-not (Test-Path -LiteralPath (Join-Path $publish $item.Name) -PathType Leaf)) {
        throw "Native publish did not produce $($item.Name)"
    }
}

Copy-Item -LiteralPath (Join-Path $work "launcher-dist\BloodborneAPLauncher") -Destination $package -Recurse
$tools = Join-Path $package "tools"
New-Item -ItemType Directory -Path $tools -Force | Out-Null
$plannerPackage = Join-Path $tools "BBEnemizerPlanner"
Copy-Item -LiteralPath (Join-Path $work "planner-dist\BBEnemizerPlanner") -Destination $plannerPackage -Recurse
Copy-Item -LiteralPath (Join-Path $work "boss-dist\BBBossEncounterBuilder") -Destination (Join-Path $tools "BBBossEncounterBuilder") -Recurse
foreach ($item in $projects) {
    $publish = Join-Path $native ([IO.Path]::GetFileNameWithoutExtension($item.Name))
    Copy-Item -LiteralPath (Join-Path $publish $item.Name) -Destination $tools
    $command = $item.PublishCommand
    & $PythonExecutable (Join-Path $PSScriptRoot 'native_source.py') record --source $nativeSource --binary (Join-Path $tools $item.Name) --command $command
    if ($LASTEXITCODE -ne 0) { throw 'Native source receipt failed.' }
}
$clientRecord = $null
if (-not $SkipClient) {
    $clientDestination = Join-Path $tools "bb-ap-client.exe"
    Copy-Item -LiteralPath ([IO.Path]::GetFullPath($ClientPath)) -Destination $clientDestination
    $clientMaterialDestination = Join-Path $tools 'source-client'
    Copy-Item -LiteralPath ([IO.Path]::GetFullPath($ClientMaterials)) -Destination $clientMaterialDestination -Recurse
    & $PythonExecutable (Join-Path $PSScriptRoot 'client_dependency_bundle.py') --verify $clientMaterialDestination --binary $clientDestination --revision $ClientRef
    if ($LASTEXITCODE -ne 0) { throw 'Packaged client source/notice verification failed.' }
    $clientRecord = [ordered]@{
        materials = 'tools/source-client'

        path = "tools/bb-ap-client.exe"
        sha256 = (Get-FileHash -LiteralPath $clientDestination -Algorithm SHA256).Hash.ToLowerInvariant()
        # The from-software-archipelago-clients commit the executable was
        # built from, when the caller knows it (CI always does).
        ref = if ($ClientRef) { $ClientRef } else { $null }
    }
}

New-Item -ItemType Directory -Path (Join-Path $package "docs") -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $repo "docs\LAUNCHER.md") -Destination (Join-Path $package "docs\LAUNCHER.md")
Copy-Item -LiteralPath (Join-Path $repo "docs\PLAYTESTING.md") -Destination (Join-Path $package "docs\PLAYTESTING.md")
Copy-Item -LiteralPath (Join-Path $repo "docs\ENEMIZER-AI.md") -Destination (Join-Path $package "docs\ENEMIZER-AI.md")
Copy-Item -LiteralPath (Join-Path $repo "docs\ENEMIZER-BOSS-CANARY.md") -Destination (Join-Path $package "docs\ENEMIZER-BOSS-CANARY.md")
Copy-Item -LiteralPath (Join-Path $repo "docs\ENEMIZER-BOSS-SHUFFLE.md") -Destination (Join-Path $package "docs\ENEMIZER-BOSS-SHUFFLE.md")
Copy-Item -LiteralPath (Join-Path $repo "SECURITY.md") -Destination (Join-Path $package "SECURITY.md")
Copy-Item -LiteralPath (Join-Path $repo "LICENSE") -Destination (Join-Path $package "LICENSE")
Copy-Item -LiteralPath (Join-Path $repo "LICENSING.md") -Destination (Join-Path $package "LICENSING.md")
Copy-Item -LiteralPath (Join-Path $repo "packaging\PACKAGE-README.txt") -Destination (Join-Path $package "README.txt")
Copy-Item -LiteralPath (Join-Path $repo "tables\Bloodborne-native-item-grant-auto-v2.CT") -Destination (Join-Path $package "tools")

# The seed generator's half of the package. The launcher installs this file
# into an Archipelago installation's custom_worlds on request, so it must be
# built BEFORE the package (./build.ps1 -Apworld) rather than alongside the
# release upload. Release still attaches build\bloodborne.apworld separately
# for people who prefer to copy it by hand.
if (-not $SkipApworld) {
    if (-not $ApworldPath) {
        $ApworldPath = Join-Path $repo "build\bloodborne.apworld"
    }
    $resolvedApworld = [IO.Path]::GetFullPath($ApworldPath)
    if (-not (Test-Path -LiteralPath $resolvedApworld -PathType Leaf)) {
        throw "bloodborne.apworld not found: $resolvedApworld. Run ./build.ps1 -Apworld first, or pass -SkipApworld for a dev build."
    }
    $worldsDestination = Join-Path $package "worlds"
    New-Item -ItemType Directory -Path $worldsDestination -Force | Out-Null
    Copy-Item -LiteralPath $resolvedApworld -Destination (Join-Path $worldsDestination "bloodborne.apworld")
    Write-Host "  bundled apworld: $resolvedApworld"
}

# SuppressionBuild is retained for old build callers; no game binder is copied.
# The launcher reconstructs its reviewed plan from the installed parameters.

& $PythonExecutable (Join-Path $PSScriptRoot 'native_source.py') export --source $nativeSource --output (Join-Path $tools 'source-native')
if ($LASTEXITCODE -ne 0) { throw 'Native source export failed.' }
Copy-Item -LiteralPath (Join-Path $repo 'licenses') -Destination (Join-Path $package 'licenses') -Recurse
& $PythonExecutable (Join-Path $PSScriptRoot 'python_runtime_notices.py') --package $package
if ($LASTEXITCODE -ne 0) { throw 'Python runtime notice collection failed.' }
& (Join-Path $PSScriptRoot 'copy_vc_runtime.ps1') -PackageRoot $package
Copy-Item -LiteralPath (Join-Path $repo 'LICENSE') -Destination (Join-Path $package 'LICENSE') -Force
Copy-Item -LiteralPath (Join-Path $repo 'LICENSING.md') -Destination (Join-Path $package 'LICENSING.md') -Force

& $PythonExecutable (Join-Path $PSScriptRoot 'distribution_audit.py') $package
if ($LASTEXITCODE -ne 0) { throw 'AP launcher still contains unreviewed game inputs; package refused.' }

$revision = (& git -C $repo rev-parse HEAD).Trim()
$dirty = -not [string]::IsNullOrWhiteSpace((& git -C $repo status --porcelain --untracked-files=no | Out-String))
$records = Get-ChildItem -LiteralPath $package -File -Recurse | Sort-Object FullName | ForEach-Object {
    [ordered]@{
        path = $_.FullName.Substring($package.Length + 1).Replace("\", "/")
        size = $_.Length
        sha256 = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    }
}
$manifest = [ordered]@{
    format = "bb-launcher-package-v1"
    platform = "win-x64"
    revision = $revision
    dirty_worktree = $dirty
    includes_client = (-not $SkipClient)
    includes_apworld = (-not $SkipApworld)
    includes_suppression = $false
    generates_suppression_from_player_install = $true
    includes_game_files = $false
    runtime_version = $runtimeVersion
    version = $versionMetadata
    client = $clientRecord
    files = @($records)
}
$manifestJson = $manifest | ConvertTo-Json -Depth 5
[IO.File]::WriteAllText(
    (Join-Path $package "package-manifest.json"),
    $manifestJson,
    [Text.UTF8Encoding]::new($false)
)

if (-not $NoArchive) {
    $archive = Join-Path $resolvedOutput "BloodborneAPLauncher-win-x64.zip"
    if (Test-Path -LiteralPath $archive) { Remove-Item -LiteralPath $archive -Force }
    Compress-Archive -LiteralPath $package -DestinationPath $archive -CompressionLevel Optimal
    Write-Host "Created $archive"
}
Write-Host "Created $package"
