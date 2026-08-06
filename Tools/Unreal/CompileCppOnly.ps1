param(
    [ValidateSet("Probe", "Install")]
    [string]$Action = "Probe"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$EngineSource = "C:\Program Files\Epic Games\UE_5.8\Engine\Source"
$VsDevCmd = "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\Common7\Tools\VsDevCmd.bat"
$ToolchainRoot = "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Tools\MSVC\14.44.35207"
$Compiler = Join-Path $ToolchainRoot "bin\Hostx64\x64\cl.exe"
$Linker = Join-Path $ToolchainRoot "bin\Hostx64\x64\link.exe"
$ResponseRoot = Join-Path $ProjectRoot "Intermediate\Build\Win64\x64\UnrealEditor\Development\Synthetic_workbench"
$CompileResponse = Join-Path $ResponseRoot "SWCaptureRig.cpp.obj.rsp"
$LinkResponse = Join-Path $ResponseRoot "UnrealEditor-Synthetic_workbench.dll.rsp"
$BinaryRoot = Join-Path $ProjectRoot "Binaries\Win64"
$ProbeDll = Join-Path $BinaryRoot "UnrealEditor-Synthetic_workbench.cpp_probe.dll"
$ProbePdb = Join-Path $BinaryRoot "UnrealEditor-Synthetic_workbench.cpp_probe.pdb"
$FinalDll = Join-Path $BinaryRoot "UnrealEditor-Synthetic_workbench.dll"
$FinalPdb = Join-Path $BinaryRoot "UnrealEditor-Synthetic_workbench.pdb"

foreach ($RequiredPath in @($EngineSource, $VsDevCmd, $Compiler, $Linker, $CompileResponse, $LinkResponse)) {
    if (-not (Test-Path -LiteralPath $RequiredPath)) {
        throw "Required cpp-only build input is missing: $RequiredPath"
    }
}

# VsDevCmd.bat resolves the toolchain through vswhere.exe, which lives in the shared
# Visual Studio Installer directory and is not always on PATH. Put it there explicitly
# so this build does not depend on ambient shell state.
$VsInstallerDir = "C:\Program Files (x86)\Microsoft Visual Studio\Installer"
if (-not (Test-Path -LiteralPath (Join-Path $VsInstallerDir "vswhere.exe"))) {
    throw "Required cpp-only build input is missing: $VsInstallerDir\vswhere.exe"
}
if (($env:PATH -split ';') -notcontains $VsInstallerDir) {
    $env:PATH = "$VsInstallerDir;$env:PATH"
}

$CompileCommand = 'call "{0}" -arch=x64 -host_arch=x64 -vcvars_ver=14.44 && "{1}" @"{2}"' -f `
    $VsDevCmd, $Compiler, $CompileResponse
Push-Location $EngineSource
try {
    & cmd.exe /d /c $CompileCommand
    $CompileExitCode = $LASTEXITCODE
}
finally {
    Pop-Location
}
if ($CompileExitCode -ne 0) {
    throw "MSVC compile failed with exit code $CompileExitCode"
}

$LinkCommand = 'call "{0}" -arch=x64 -host_arch=x64 -vcvars_ver=14.44 && "{1}" @"{2}" /OUT:"{3}" /PDB:"{4}"' -f `
    $VsDevCmd, $Linker, $LinkResponse, $ProbeDll, $ProbePdb
Push-Location $EngineSource
try {
    & cmd.exe /d /c $LinkCommand
    $LinkExitCode = $LASTEXITCODE
}
finally {
    Pop-Location
}
if ($LinkExitCode -ne 0) {
    throw "MSVC probe link failed with exit code $LinkExitCode"
}

$ProbeHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $ProbeDll).Hash
Write-Output "CPP_PROBE_OK dll=$ProbeDll sha256=$ProbeHash"

if ($Action -eq "Install") {
    $Lifecycle = Join-Path $PSScriptRoot "SafeEditorLifecycle.ps1"
    $Status = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $Lifecycle -Action Status 2>&1
    if ($LASTEXITCODE -ne 0 -or $Status -notcontains "EDITOR_CONFIRMED_CLOSED") {
        throw "Refusing DLL install because safe lifecycle did not prove a normal Editor shutdown: $Status"
    }
    Copy-Item -LiteralPath $ProbeDll -Destination $FinalDll -Force
    Copy-Item -LiteralPath $ProbePdb -Destination $FinalPdb -Force
    $InstalledHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $FinalDll).Hash
    if ($InstalledHash -ne $ProbeHash) {
        throw "Installed DLL hash does not match the linked probe"
    }
    $InstalledItem = Get-Item -LiteralPath $FinalDll
    Write-Output "CPP_INSTALL_OK dll=$FinalDll sha256=$InstalledHash timestamp=$($InstalledItem.LastWriteTimeUtc.ToString('o'))"
}
