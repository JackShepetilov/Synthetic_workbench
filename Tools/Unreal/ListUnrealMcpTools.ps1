param([int]$TimeoutSeconds = 30)

$ErrorActionPreference = "Stop"
$Uri = "http://127.0.0.1:8000/mcp"
$Headers = @{ Accept = "application/json, text/event-stream" }
$Initialize = @{
    jsonrpc = "2.0"; id = 1; method = "initialize"
    params = @{
        protocolVersion = "2025-11-25"; capabilities = @{}
        clientInfo = @{ name = "synthetic-workbench-discovery"; version = "1.0" }
    }
} | ConvertTo-Json -Depth 8 -Compress
$Response = Invoke-WebRequest -UseBasicParsing -Uri $Uri -Method Post -Headers $Headers `
    -ContentType "application/json" -Body $Initialize -TimeoutSec $TimeoutSeconds
$Headers["Mcp-Session-Id"] = $Response.Headers["Mcp-Session-Id"]
$Notification = @{
    jsonrpc = "2.0"; method = "notifications/initialized"; params = @{}
} | ConvertTo-Json -Compress
Invoke-WebRequest -UseBasicParsing -Uri $Uri -Method Post -Headers $Headers `
    -ContentType "application/json" -Body $Notification -TimeoutSec $TimeoutSeconds | Out-Null
$ListCall = @{ jsonrpc = "2.0"; id = 2; method = "tools/list"; params = @{} } |
    ConvertTo-Json -Compress
$ListResponse = Invoke-WebRequest -UseBasicParsing -Uri $Uri -Method Post -Headers $Headers `
    -ContentType "application/json" -Body $ListCall -TimeoutSec $TimeoutSeconds
$ListResponse.Content
