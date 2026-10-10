$ErrorActionPreference = 'Stop'
$repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$scratch = Join-Path $repo ("build/vc-runtime-tests/" + [Guid]::NewGuid().ToString('N'))
$helper = Join-Path $repo 'packaging/copy_vc_runtime.ps1'

function New-TestPackage([string]$Name) {
    $package = Join-Path $scratch $Name
    New-Item -ItemType Directory -Path (Join-Path $package 'licenses') -Force | Out-Null
    Copy-Item -LiteralPath (Join-Path $repo 'licenses/microsoft-vc-runtime') `
        -Destination (Join-Path $package 'licenses') -Recurse
    [IO.File]::WriteAllText((Join-Path $package 'vcruntime140.dll'), 'authored placeholder')
    return $package
}

function Assert-RefusedBeforeCopy([string]$Package, [string]$Expected) {
    $binary = Join-Path $Package 'vcruntime140.dll'
    $before = (Get-FileHash -LiteralPath $binary).Hash
    $refused = $false
    try { & $helper -PackageRoot $Package }
    catch {
        if ($_.Exception.Message -notmatch $Expected) { throw }
        $refused = $true
    }
    if (-not $refused) { throw "Expected runtime-copy refusal: $Expected" }
    if ((Get-FileHash -LiteralPath $binary).Hash -ne $before) { throw 'Refused package was modified' }
    if (Test-Path -LiteralPath (Join-Path $Package 'licenses/microsoft-vc-runtime/provenance.json')) {
        throw 'Refused package received a success receipt'
    }
}

$changedTerms = New-TestPackage 'changed-terms'
[IO.File]::WriteAllText((Join-Path $changedTerms 'licenses/microsoft-vc-runtime/LICENSE.docx'), 'altered license')
Assert-RefusedBeforeCopy $changedTerms 'terms are missing or changed'

$debug = New-TestPackage 'debug-runtime'
[IO.File]::WriteAllText((Join-Path $debug 'vcruntime140d.dll'), 'authored debug placeholder')
Assert-RefusedBeforeCopy $debug 'Unexpected VC runtime component'

$unsigned = New-TestPackage 'invalid-signature'
function Get-AuthenticodeSignature { [pscustomobject]@{ Status = 'NotSigned'; SignerCertificate = $null } }
try { Assert-RefusedBeforeCopy $unsigned 'valid Microsoft signature' }
finally { Remove-Item Function:/Get-AuthenticodeSignature }
Write-Host 'VC runtime refusal checks passed: altered terms, debug name, invalid signature; no files copied'
