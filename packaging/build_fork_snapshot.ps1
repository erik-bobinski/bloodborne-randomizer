[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$SourceRoot,
    [Parameter(Mandatory=$true)][string]$QtRoot,
    [string]$ClangCl = 'clang-cl.exe',
    [string]$Ninja = 'ninja.exe',
    [int]$Parallel = 4
)
$ErrorActionPreference = 'Stop'
if (-not $env:INCLUDE -or -not $env:LIB) { throw 'Use an x64 Visual Studio developer shell.' }
$qtVersion = (& (Join-Path $QtRoot 'bin/qmake.exe') -query QT_VERSION | Out-String).Trim()
if ($LASTEXITCODE -ne 0 -or $qtVersion -ne '6.10.0') { throw 'Qt 6.10.0 dynamic MSVC x64 SDK is required.' }
$build = Join-Path $SourceRoot 'build-source'
$env:PATH = "$(Join-Path $QtRoot 'bin');$env:PATH"
& cmake -S $SourceRoot -B $build -G Ninja `
    -DCMAKE_BUILD_TYPE=RelWithDebInfo -DBB_AP_FORK=ON -DBB_AP_BUILD_TESTS=ON `
    -DBUILD_TESTING=ON -DFORCE_UAC=OFF -DUSE_WEBENGINE=OFF -DCRYPTOPP_DISABLE_ASM=ON `
    "-DCMAKE_C_COMPILER=$ClangCl" "-DCMAKE_CXX_COMPILER=$ClangCl" `
    "-DCMAKE_MAKE_PROGRAM=$Ninja" "-DCMAKE_PREFIX_PATH=$QtRoot"
if ($LASTEXITCODE -ne 0) { throw 'CMake configure failed.' }
& cmake --build $build --target BB_Launcher modservice_test regular_settings_import_test --parallel $Parallel
if ($LASTEXITCODE -ne 0) { throw 'Source build failed.' }
$env:QT_QPA_PLATFORM = 'offscreen'
& ctest --test-dir $build --output-on-failure --no-tests=error -R '^(modservice_test|regular_settings_import_test)$'
if ($LASTEXITCODE -ne 0) { throw 'Source tests failed.' }
Write-Output (Join-Path $build 'BB_Launcher.exe')
