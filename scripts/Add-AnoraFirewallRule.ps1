$ErrorActionPreference = 'Stop'
$ruleName = 'Anora LAN 8787 TCP In'
$existing = Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue
if (-not $existing) {
    New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8787 -Profile Any | Out-Null
    Write-Host 'Rule created'
} else {
    Set-NetFirewallRule -DisplayName $ruleName -Profile Any -Direction Inbound -Action Allow | Out-Null
    Write-Host 'Rule updated'
}
Get-NetFirewallRule -DisplayName $ruleName | Select-Object DisplayName, Profile, Enabled, Direction, Action | Format-Table -Auto
