[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$PackageRoot,
    [Parameter(Mandatory = $true)]
    [string]$ReleaseVersion
)

# Check the Windows version resources build_standalone.ps1 -ReleaseVersion
# stamps, the bundled standalone-version.json the app displays, and the
# manifest, against the release version. Modelled on
# packaging/verify_version_metadata.ps1 (the Archipelago package's check).

$ErrorActionPreference = "Stop"
$package = [IO.Path]::GetFullPath($PackageRoot)
$expectedProductVersion = $ReleaseVersion.Trim()
if ($expectedProductVersion.StartsWith("standalone-v")) {
    $expectedProductVersion = $expectedProductVersion.Substring("standalone-v".Length)
}
if ($expectedProductVersion -cnotmatch '^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(-rc\.[1-9]\d*)?$') {
    throw "Not a standalone release version: $ReleaseVersion"
}

$manifestPath = Join-Path $package "package-manifest.json"
if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) {
    throw "Package manifest not found: $manifestPath"
}
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
if ($manifest.product_version -ne $expectedProductVersion) {
    throw "Manifest product_version is $($manifest.product_version), expected $expectedProductVersion"
}
if (-not $manifest.version -or $manifest.version.product_version -ne $expectedProductVersion) {
    throw "Manifest version metadata does not carry $expectedProductVersion"
}
if ($manifest.version.release_tag -ne "standalone-v$expectedProductVersion") {
    throw "Manifest release tag is $($manifest.version.release_tag), expected standalone-v$expectedProductVersion"
}

$stampPath = Join-Path $package "_internal\standalone-version.json"
if (-not (Test-Path -LiteralPath $stampPath -PathType Leaf)) {
    throw "The package does not bundle standalone-version.json, so the app would show 'dev'"
}
$stamp = Get-Content -LiteralPath $stampPath -Raw | ConvertFrom-Json
if ($stamp.product_version -ne $expectedProductVersion) {
    throw "standalone-version.json says $($stamp.product_version), expected $expectedProductVersion"
}

$expectedFileVersion = [string]$manifest.version.file_version
$catalog = @(
    @{ Path = "BloodborneRandomizer.exe"; Description = $manifest.version.executables."BloodborneRandomizer.exe".description; Original = "BloodborneRandomizer.exe" },
    @{ Path = "BloodborneRandomizerGUI.exe"; Description = $manifest.version.executables."BloodborneRandomizerGUI.exe".description; Original = "BloodborneRandomizerGUI.exe" },
    @{ Path = "tools\BBStandaloneItemWriter.exe"; Description = $manifest.version.native_writers."BBStandaloneItemWriter.exe".description; Original = $manifest.version.native_writers."BBStandaloneItemWriter.exe".original_filename },
    @{ Path = "tools\BBStandaloneEnemyWriter.exe"; Description = $manifest.version.native_writers."BBStandaloneEnemyWriter.exe".description; Original = $manifest.version.native_writers."BBStandaloneEnemyWriter.exe".original_filename }
)
foreach ($item in $catalog) {
    if (-not $item.Description -or -not $item.Original) {
        throw "Manifest version metadata lacks the description of $($item.Path)"
    }
    $path = Join-Path $package $item.Path
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "Version metadata target is missing: $($item.Path)"
    }
    $info = (Get-Item -LiteralPath $path).VersionInfo
    $expected = [ordered]@{
        ProductName = [string]$manifest.version.product_name
        FileDescription = [string]$item.Description
        CompanyName = [string]$manifest.version.publisher
        ProductVersion = $expectedProductVersion
        FileVersion = $expectedFileVersion
        OriginalFilename = [string]$item.Original
        LegalCopyright = [string]$manifest.version.copyright
    }
    foreach ($property in $expected.Keys) {
        $actual = [string]$info.$property
        if ($actual -ne [string]$expected[$property]) {
            throw "$($item.Path) $property is '$actual', expected '$($expected[$property])'"
        }
    }
    Write-Host "VERSION VERIFIED $($item.Path) | $($info.ProductVersion) | $($info.FileVersion)"
}
