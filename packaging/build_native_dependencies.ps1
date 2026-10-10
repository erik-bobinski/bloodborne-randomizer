[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$SourceDirectory,
    [Parameter(Mandatory = $true)][string]$WorkDirectory,
    [string]$PythonExecutable = 'python',
    [string[]]$PythonPrefix = @(),
    [string]$VisualStudioRoot,
    [string]$WindowsSdkRoot = "${env:ProgramFiles(x86)}/Windows Kits/10"
)
$ErrorActionPreference = 'Stop'
$repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$recipes = Join-Path $repo 'tools/native_dependencies'
if (-not $VisualStudioRoot) {
    $vswhere = "${env:ProgramFiles(x86)}/Microsoft Visual Studio/Installer/vswhere.exe"
    if (-not (Test-Path -LiteralPath $vswhere -PathType Leaf)) {
        throw 'Visual Studio discovery unavailable; provide VisualStudioRoot'
    }
    $VisualStudioRoot = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    if ($LASTEXITCODE -ne 0 -or -not $VisualStudioRoot) {
        throw 'Visual Studio C++ toolchain not found'
    }
    $VisualStudioRoot = $VisualStudioRoot.Trim()
}
# Python recipes validate exact compiler, SDK, source and runtime inputs.
# Never fall back to a NuGet native binary when this build fails.
$downloads = Join-Path $WorkDirectory 'downloads'
$sources = Join-Path $WorkDirectory 'sources'
$build = Join-Path $WorkDirectory 'build'
$acceptance = Join-Path $WorkDirectory 'publish-acceptance'
& $PythonExecutable @PythonPrefix (Join-Path $recipes 'collect_sources.py') --fetch --downloads $downloads --output $sources
if ($LASTEXITCODE -ne 0) { throw 'Compression source acquisition failed' }
& $PythonExecutable @PythonPrefix (Join-Path $recipes 'integrate.py') --source $SourceDirectory --sources $sources --work $build --visual-studio $VisualStudioRoot --windows-sdk $WindowsSdkRoot
if ($LASTEXITCODE -ne 0) { throw 'Compression source build/integration failed' }
& $PythonExecutable @PythonPrefix (Join-Path $recipes 'test_publish.py') --source $SourceDirectory --work $acceptance
if ($LASTEXITCODE -ne 0) { throw 'Compression publish acceptance failed' }
& $PythonExecutable @PythonPrefix (Join-Path $recipes 'runtime_distribution.py') --source $SourceDirectory --downloads (Join-Path $WorkDirectory 'runtime-downloads')
if ($LASTEXITCODE -ne 0) { throw 'Runtime source acquisition/distribution failed' }
& $PythonExecutable @PythonPrefix (Join-Path $PSScriptRoot 'native_source.py') verify --source $SourceDirectory
if ($LASTEXITCODE -ne 0) { throw 'Source inputs changed during dependency acceptance' }
