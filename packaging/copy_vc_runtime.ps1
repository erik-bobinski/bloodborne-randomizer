[CmdletBinding()]
param([Parameter(Mandatory = $true)][string]$PackageRoot)
$ErrorActionPreference = 'Stop'

# Use the installed VS 2022 release redist, never PATH, System32 or debug DLLs.
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio/Installer/vswhere.exe'
if (-not (Test-Path -LiteralPath $vswhere -PathType Leaf)) { throw 'Visual Studio 2022 discovery tool is unavailable' }
$installation = & $vswhere -latest -products '*' -version '[17.0,18.0)' `
    -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -format json -utf8 | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or @($installation).Count -ne 1 -or -not $installation.isComplete) {
    throw 'A complete Visual Studio 2022 C++ installation is required for runtime provenance'
}
$vsRoot = [IO.Path]::GetFullPath($installation.installationPath)
$versionFile = Join-Path $vsRoot 'VC/Auxiliary/Build/Microsoft.VCRedistVersion.default.txt'
$version = (Get-Content -LiteralPath $versionFile -Raw).Trim()
if ($version -notmatch '^14\.\d+\.\d+$') { throw 'Unreviewed VC runtime version layout' }
$sourceRoot = Join-Path $vsRoot "VC/Redist/MSVC/$version/x64/Microsoft.VC143.CRT"
$package = [IO.Path]::GetFullPath($PackageRoot).TrimEnd([IO.Path]::DirectorySeparatorChar)
$noticeRoot = Join-Path $package 'licenses/microsoft-vc-runtime'
$terms = Get-Content -LiteralPath (Join-Path $noticeRoot 'SOURCE.json') -Raw | ConvertFrom-Json
if ((Get-FileHash -LiteralPath (Join-Path $noticeRoot 'LICENSE.docx') -Algorithm SHA256).Hash.ToLowerInvariant() -ne $terms.original_docx_sha256) {
    throw 'Microsoft runtime terms are missing or changed'
}
$targets = @(Get-ChildItem -LiteralPath $package -Recurse -File -Filter 'vcruntime*.dll' | ForEach-Object { $_.FullName })
# The Rust client imports VCRUNTIME140 directly. Python's _internal runtime
# directory is not an app-local search directory for this separate executable.
foreach ($client in @(Get-ChildItem -LiteralPath $package -Recurse -File -Filter 'bb-ap-client.exe')) {
    $targets += Join-Path $client.DirectoryName 'vcruntime140.dll'
}
$targets = @($targets | Sort-Object -Unique)
if (-not $targets.Count) { throw 'No app-local VC runtime files found in the frozen package' }
$prepared = @()
foreach ($target in $targets) {
    $targetName = [IO.Path]::GetFileName($target)
    if ($targetName.ToLowerInvariant() -notin @('vcruntime140.dll', 'vcruntime140_1.dll')) {
        throw "Unexpected VC runtime component: $targetName"
    }
    $source = Join-Path $sourceRoot $targetName
    $signature = Get-AuthenticodeSignature -LiteralPath $source
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation(?:,|$)') {
        throw "VC runtime source lacks a valid Microsoft signature: $source"
    }
    $prepared += [pscustomobject]@{
        target = $target
        source = $source
        path = $target.Substring($package.Length + 1).Replace('\', '/')
        sha256 = (Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash.ToLowerInvariant()
        file_version = (Get-Item -LiteralPath $source).VersionInfo.FileVersion
    }
}
# Validate every source before changing any package file.
foreach ($item in $prepared) {
    Copy-Item -LiteralPath $item.source -Destination $item.target -Force
    if ((Get-FileHash -LiteralPath $item.target -Algorithm SHA256).Hash.ToLowerInvariant() -ne $item.sha256) {
        throw 'VC runtime copy changed the source bytes'
    }
}
$receipt = [ordered]@{
    format = 'bb-vc-runtime-provenance-v1'
    visual_studio_product = $installation.productId
    visual_studio_version = $installation.installationVersion
    redist_version = $version
    source_layout = 'VC/Redist/MSVC/<version>/x64/Microsoft.VC143.CRT'
    distribution_terms = 'https://learn.microsoft.com/en-us/visualstudio/releases/2022/redistribution'
    files = @($prepared | ForEach-Object { [ordered]@{path=$_.path; sha256=$_.sha256; file_version=$_.file_version} })
}
[IO.File]::WriteAllText((Join-Path $noticeRoot 'provenance.json'),
    ($receipt | ConvertTo-Json -Depth 5) + [Environment]::NewLine, [Text.UTF8Encoding]::new($false))
Write-Host "Copied $($prepared.Count) signed VC runtime files from Visual Studio release redist $version"
