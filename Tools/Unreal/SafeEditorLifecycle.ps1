param(
    [ValidateSet("Status", "Start", "Stop", "Restart")]
    [string]$Action = "Status",
    [int]$TimeoutSeconds = 240,
    [switch]$UserConfirmedClosed
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$ProjectFile = Join-Path $ProjectRoot "Synthetic_workbench.uproject"
$EditorFile = "C:\Program Files\Epic Games\UE_5.8\Engine\Binaries\Win64\UnrealEditor.exe"
$LogFile = Join-Path $ProjectRoot "Saved\Logs\Synthetic_workbench.log"
$ModuleFile = Join-Path $ProjectRoot "Binaries\Win64\UnrealEditor-Synthetic_workbench.dll"
$McpUri = "http://127.0.0.1:8000/mcp"


function New-McpSession {
    $headers = @{ Accept = "application/json, text/event-stream" }
    $initialize = @{
        jsonrpc = "2.0"
        id = 1
        method = "initialize"
        params = @{
            protocolVersion = "2025-03-26"
            capabilities = @{}
            clientInfo = @{ name = "synthetic-workbench-lifecycle"; version = "1.0" }
        }
    } | ConvertTo-Json -Depth 8 -Compress
    $response = Invoke-WebRequest -UseBasicParsing -Uri $McpUri -Method Post `
        -Headers $headers -ContentType "application/json" -Body $initialize -TimeoutSec 6
    $headers["Mcp-Session-Id"] = $response.Headers["Mcp-Session-Id"]
    return $headers
}


function Test-McpReady {
    try {
        $null = New-McpSession
        return $true
    }
    catch {
        return $false
    }
}


function Wait-McpState([bool]$ExpectedReady) {
    $deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
    while ([DateTime]::UtcNow -lt $deadline) {
        if ((Test-McpReady) -eq $ExpectedReady) {
            return
        }
        Start-Sleep -Seconds 2
    }
    throw "Timed out waiting for MCP ready=$ExpectedReady after $TimeoutSeconds seconds"
}


function Assert-PreviousEditorClosed {
    if (-not (Test-Path -LiteralPath $LogFile)) {
        throw "Cannot prove a previous normal shutdown because the project log is missing"
    }
    $tail = Get-Content -LiteralPath $LogFile -Tail 120
    if ($tail -match "Log file closed|LogExit: Exiting") {
        return
    }
    # Exclusive openability of both files is the actual proof that no Editor process
    # holds this project: a running Editor keeps its module DLL mapped and its log open.
    function Test-EditorFilesReleased {
        foreach ($path in @($LogFile, $ModuleFile)) {
            if (-not (Test-Path -LiteralPath $path)) {
                return $false
            }
            try {
                $stream = [System.IO.File]::Open(
                    $path,
                    [System.IO.FileMode]::Open,
                    [System.IO.FileAccess]::Read,
                    [System.IO.FileShare]::None
                )
                $stream.Dispose()
            }
            catch {
                return $false
            }
        }
        return $true
    }

    if (($tail -match "GPU Crashed or D3D Device Removed") -and
        ($tail -match "Engine exit requested")) {
        if (-not (Test-EditorFilesReleased)) {
            throw "GPU crash was logged, but an Editor file is still held; refusing another launch"
        }
        Write-Output "EDITOR_CRASH_EXIT_CONFIRMED_BY_RELEASED_FILES"
        return
    }

    # A start that timed out is terminated by Start-Editor through the exact process
    # handle it created, which leaves the log truncated mid-startup with no exit marker.
    # That is a known, script-caused termination rather than an unexplained
    # disappearance, and the file-release test proves it as well as it proves a crash
    # exit. The marker names this case rather than claiming a user confirmed anything.
    if (Test-EditorFilesReleased) {
        Write-Output "EDITOR_INCOMPLETE_SHUTDOWN_CONFIRMED_BY_RELEASED_FILES"
        return
    }
    throw "MCP is offline, the project log does not prove a completed shutdown, and Editor files are still held; refusing to launch another Editor"
}


function Stop-Editor {
    if (-not (Test-McpReady)) {
        throw "MCP is unavailable before shutdown; refusing OS-level process inspection or termination"
    }
    $headers = New-McpSession
    $initialized = @{
        jsonrpc = "2.0"
        method = "notifications/initialized"
        params = @{}
    } | ConvertTo-Json -Compress
    Invoke-WebRequest -UseBasicParsing -Uri $McpUri -Method Post -Headers $headers `
        -ContentType "application/json" -Body $initialized -TimeoutSec 10 | Out-Null
    $code = @"
import unreal
saved = unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, True)
print(f'SAVED={saved}')
unreal.SystemLibrary.quit_editor()
"@
    $call = @{
        jsonrpc = "2.0"
        id = 2
        method = "tools/call"
        params = @{
            name = "execute_python_code"
            arguments = @{ code = $code }
        }
    } | ConvertTo-Json -Depth 12 -Compress
    $response = $null
    $logLengthBeforeCall = if (Test-Path -LiteralPath $LogFile) {
        (Get-Item -LiteralPath $LogFile).Length
    } else {
        0
    }
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri $McpUri -Method Post `
            -Headers $headers -ContentType "application/json" -Body $call -TimeoutSec 30
    }
    catch {
        # Unreal may close the MCP socket while servicing quit_editor. That is not
        # failure or success evidence by itself; require the same save marker in
        # the project log, then continue to the endpoint/log shutdown proofs.
        $stream = [System.IO.File]::Open(
            $LogFile,
            [System.IO.FileMode]::Open,
            [System.IO.FileAccess]::Read,
            [System.IO.FileShare]::ReadWrite
        )
        try {
            $null = $stream.Seek($logLengthBeforeCall, [System.IO.SeekOrigin]::Begin)
            $reader = [System.IO.StreamReader]::new($stream)
            $appendedLog = $reader.ReadToEnd()
            $reader.Dispose()
        }
        finally {
            $stream.Dispose()
        }
        if ($appendedLog -notmatch "LogPython: SAVED=True") {
            throw "MCP disconnected during shutdown without a project-log save confirmation: $($_.Exception.Message)"
        }
        Write-Warning "MCP disconnected during quit_editor; save was confirmed in the project log"
    }
    if ($null -ne $response -and $response.Content -notmatch "SAVED=True") {
        throw "Unreal did not confirm dirty-package save before shutdown"
    }
    Wait-McpState $false
    $deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
    while ([DateTime]::UtcNow -lt $deadline) {
        if (Test-Path -LiteralPath $LogFile) {
            $tail = Get-Content -LiteralPath $LogFile -Tail 120
            if ($tail -match "Log file closed|LogExit: Exiting") {
                Write-Output "EDITOR_STOPPED_SAFELY"
                return
            }
        }
        Start-Sleep -Seconds 2
    }
    throw "MCP stopped, but the project log did not confirm complete Editor shutdown"
}


function Start-Editor {
    if (Test-McpReady) {
        Write-Output "EDITOR_ALREADY_READY"
        return
    }
    if ($UserConfirmedClosed) {
        Write-Output "EDITOR_CLOSED_CONFIRMED_BY_USER"
    }
    else {
        Assert-PreviousEditorClosed
    }

    $quotedProject = '"' + $ProjectFile + '"'
    $previousSkipSdkSetup = [Environment]::GetEnvironmentVariable(
        "UE_SKIP_UBT_SDK_SETUP",
        [EnvironmentVariableTarget]::Process
    )
    $editorProcess = $null
    try {
        # UE 5.8 has two independent dotnet launch paths during startup:
        # TurnkeySupport is suppressed by -unattended, while TargetPlatformManager
        # checks this engine-owned environment variable before invoking UBT for
        # ValidatePlatforms. Scope the variable to this child launch only.
        $env:UE_SKIP_UBT_SDK_SETUP = "1"
        $editorProcess = Start-Process -FilePath $EditorFile `
            -ArgumentList @($quotedProject, "-unattended", "-ModelContextProtocolStartServer") `
            -WindowStyle Minimized `
            -PassThru
    }
    finally {
        if ($null -eq $previousSkipSdkSetup) {
            Remove-Item Env:UE_SKIP_UBT_SDK_SETUP -ErrorAction SilentlyContinue
        }
        else {
            $env:UE_SKIP_UBT_SDK_SETUP = $previousSkipSdkSetup
        }
    }

    try {
        Wait-McpState $true
        # The command line is written early, but the log is rotated at process start and
        # MCP can answer before the new file is flushed. A single read raced that and
        # killed a healthy Editor, so poll briefly for the marker instead.
        $startupLog = ""
        $flagDeadline = [DateTime]::UtcNow.AddSeconds(60)
        while ([DateTime]::UtcNow -lt $flagDeadline) {
            $startupLog = Get-Content -LiteralPath $LogFile -Raw -ErrorAction SilentlyContinue
            if ($startupLog -match "LogInit: Command Line:.*-unattended") {
                break
            }
            Start-Sleep -Seconds 2
        }
        if ($startupLog -notmatch "LogInit: Command Line:.*-unattended") {
            throw "Editor reached MCP without proving the required -unattended flag"
        }
        if ($startupLog -match "Running Turnkey SDK detection") {
            throw "Editor startup unexpectedly invoked Turnkey SDK detection"
        }
        if ($startupLog -match "Launching UnrealBuildTool") {
            throw "Editor startup unexpectedly invoked AutoSDK UnrealBuildTool validation"
        }
        if ($startupLog -match "Unable to determine a valid Zen data path") {
            throw "Editor startup inherited an invalid sandbox Zen data path"
        }
    }
    catch {
        # This is not process enumeration: it is the exact process handle returned
        # by the Start-Process call above. A failed startup must never be orphaned.
        if ($null -ne $editorProcess -and -not $editorProcess.HasExited) {
            $editorProcess.Kill()
            $editorProcess.WaitForExit(10000) | Out-Null
            Write-Warning "Terminated the exact Unreal Editor instance whose startup failed"
        }
        throw
    }
    Write-Output "EDITOR_STARTED_SAFELY pid=$($editorProcess.Id)"
}


switch ($Action) {
    "Status" {
        if (Test-McpReady) {
            Write-Output "MCP_READY"
        }
        else {
            Assert-PreviousEditorClosed
            Write-Output "EDITOR_CONFIRMED_CLOSED"
        }
    }
    "Start" { Start-Editor }
    "Stop" { Stop-Editor }
    "Restart" {
        Stop-Editor
        Start-Editor
    }
}
