param(
    [ValidateSet("Status", "Start", "Stop", "Restart")]
    [string]$Action = "Status",
    [int]$TimeoutSeconds = 240
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$ProjectFile = Join-Path $ProjectRoot "Synthetic_workbench.uproject"
$EditorFile = "C:\Program Files\Epic Games\UE_5.8\Engine\Binaries\Win64\UnrealEditor.exe"
$LogFile = Join-Path $ProjectRoot "Saved\Logs\Synthetic_workbench.log"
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
    if (-not ($tail -match "Log file closed|LogExit: Exiting")) {
        throw "MCP is offline but the project log does not prove a completed shutdown; refusing to launch another Editor"
    }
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
    $response = Invoke-WebRequest -UseBasicParsing -Uri $McpUri -Method Post `
        -Headers $headers -ContentType "application/json" -Body $call -TimeoutSec 30
    if ($response.Content -notmatch "SAVED=True") {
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
    Assert-PreviousEditorClosed
    $quotedProject = '"' + $ProjectFile + '"'
    Start-Process -FilePath $EditorFile `
        -ArgumentList @($quotedProject, "-ModelContextProtocolStartServer") `
        -WindowStyle Normal
    Wait-McpState $true
    Write-Output "EDITOR_STARTED_SAFELY"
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
