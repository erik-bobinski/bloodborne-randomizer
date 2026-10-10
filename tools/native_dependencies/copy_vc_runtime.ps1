[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$VisualStudioRoot,
      [Parameter(Mandatory=$true)][string]$Output)
$ErrorActionPreference = 'Stop'
$version = (Get-Content -LiteralPath (Join-Path $VisualStudioRoot 'VC/Auxiliary/Build/Microsoft.VCRedistVersion.default.txt') -Raw).Trim()
if ($version -ne '14.44.35112') { throw 'Changed VC runtime version requires review' }
$source = Join-Path $VisualStudioRoot "VC/Redist/MSVC/$version/x64/Microsoft.VC143.CRT/vcruntime140.dll"
$signature = Get-AuthenticodeSignature -LiteralPath $source
if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation(?:,|$)') {
    throw 'VC runtime source lacks a valid Microsoft signature'
}
if (Test-Path -LiteralPath $Output) { throw 'Runtime output must be new' }
$null = New-Item -ItemType Directory -Path $Output
Copy-Item -LiteralPath $source -Destination (Join-Path $Output 'vcruntime140.dll')
$hash = (Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash.ToLowerInvariant()
if ((Get-FileHash -LiteralPath (Join-Path $Output 'vcruntime140.dll') -Algorithm SHA256).Hash.ToLowerInvariant() -ne $hash) {
    throw 'Runtime copy differs from verified source'
}
$record = [ordered]@{
    format = 'er-vc-runtime-provenance-v1'
    redist_version = $version
    file_version = (Get-Item -LiteralPath $source).VersionInfo.FileVersion
    sha256 = $hash
    signature_status = 'Valid'
    signer = $signature.SignerCertificate.Subject
    source_layout = 'VC/Redist/MSVC/14.44.35112/x64/Microsoft.VC143.CRT/vcruntime140.dll'
    distribution_terms = 'https://learn.microsoft.com/en-us/visualstudio/releases/2022/redistribution'
}
[IO.File]::WriteAllText((Join-Path $Output 'provenance.json'), ($record | ConvertTo-Json) + "`n", [Text.UTF8Encoding]::new($false))
