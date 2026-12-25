# Starts Haberci and, when the UI is open to the network (UI_BIND_ADDR other than 127.0.0.1 in .env),
# makes sure Windows Firewall lets the UI port in on private networks.
# Safe to run every time: the firewall rule is added (admin prompt) only when it is missing or on another port.
#
#   powershell -ExecutionPolicy Bypass -File scripts\start.ps1 [-NoFirewall] [-NoWait]
param(
    [switch]$NoFirewall,
    [switch]$NoWait
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

# --- settings from .env (same names Docker Compose reads) ---
$cfg = @{}
$envFile = Join-Path $root '.env'
if (Test-Path $envFile) {
    foreach ($line in Get-Content $envFile) {
        $t = $line.Trim()
        if ($t.Length -eq 0 -or $t.StartsWith('#')) { continue }
        $eq = $t.IndexOf('=')
        if ($eq -lt 1) { continue }
        $cfg[$t.Substring(0, $eq).Trim()] = $t.Substring($eq + 1).Trim()
    }
}
$port = if ($cfg['UI_HOST_PORT']) { $cfg['UI_HOST_PORT'] } else { '8090' }
$bind = if ($cfg['UI_BIND_ADDR']) { $cfg['UI_BIND_ADDR'] } else { '127.0.0.1' }
$ruleName = 'Haberci UI'

# --- 1. firewall rule (only when the UI listens beyond localhost) ---
if (-not $NoFirewall -and $bind -ne '127.0.0.1') {
    $rule = Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue | Select-Object -First 1
    $fix = $null
    if (-not $rule) {
        Write-Host "Firewall: adding '$ruleName' for TCP $port (private networks) - Windows will ask for admin rights."
        $fix = "New-NetFirewallRule -DisplayName '$ruleName' -Direction Inbound -Protocol TCP -LocalPort $port -Profile Private -Action Allow | Out-Null"
    } else {
        $current = ($rule | Get-NetFirewallPortFilter).LocalPort
        if ("$current" -ne "$port" -or $rule.Enabled -ne 'True') {
            Write-Host "Firewall: updating '$ruleName' to TCP $port - Windows will ask for admin rights."
            $fix = "Set-NetFirewallRule -DisplayName '$ruleName' -LocalPort $port -Enabled True"
        } else {
            Write-Host "Firewall: '$ruleName' already allows TCP $port."
        }
    }
    if ($fix) {
        # EncodedCommand: the command reaches the elevated PowerShell intact, whatever its quoting
        $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes("`$ErrorActionPreference='Stop'; $fix"))
        try {
            Start-Process powershell -Verb RunAs -Wait -ArgumentList '-NoProfile', '-EncodedCommand', $encoded | Out-Null
        } catch {
            Write-Warning 'Firewall: admin prompt declined.'
        }
        # trust only what is there afterwards, not the elevated process's exit code
        $after = Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($after -and "$(($after | Get-NetFirewallPortFilter).LocalPort)" -eq "$port" -and $after.Enabled -eq 'True') {
            Write-Host "Firewall: '$ruleName' allows TCP $port."
        } else {
            Write-Warning "Firewall: rule is not in place; other computers cannot reach the UI. In an admin PowerShell run:"
            Write-Warning "  New-NetFirewallRule -DisplayName '$ruleName' -Direction Inbound -Protocol TCP -LocalPort $port -Profile Private -Action Allow"
        }
    }
}

# --- 2. Docker ---
function Test-Docker { docker info *> $null; return $LASTEXITCODE -eq 0 }
if (-not (Test-Docker)) {
    $desktop = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
    if (-not (Test-Path $desktop)) { throw "Docker is not running and Docker Desktop was not found at $desktop" }
    Write-Host 'Docker: starting Docker Desktop...'
    Start-Process $desktop
    $deadline = (Get-Date).AddMinutes(3)
    while (-not (Test-Docker)) {
        if ((Get-Date) -gt $deadline) { throw 'Docker did not start within 3 minutes.' }
        Start-Sleep -Seconds 3
    }
}

# --- 3. stack (existing images; builds only an image that does not exist yet) ---
Write-Host 'Stack: docker compose up -d'
docker compose up -d
if ($LASTEXITCODE -ne 0) { throw "docker compose up failed (exit $LASTEXITCODE)" }

# --- 4. wait until the UI and the API behind it answer ---
$local = "http://127.0.0.1:$port"
if (-not $NoWait) {
    $deadline = (Get-Date).AddMinutes(3)
    $ok = $false
    while ((Get-Date) -lt $deadline) {
        try {
            if ((Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 "$local/api/v1/health/ready").StatusCode -eq 200) { $ok = $true; break }
        } catch { }
        Start-Sleep -Seconds 3
    }
    if ($ok) { Write-Host 'Health: ready' } else { Write-Warning "Health: $local/api/v1/health/ready did not answer 200 within 3 minutes (docker compose ps / logs api)." }
}

Write-Host ''
Write-Host "Haberci: $local"
if ($bind -ne '127.0.0.1') {
    Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.PrefixOrigin -in 'Dhcp', 'Manual' -and $_.IPAddress -notlike '169.254.*' -and $_.InterfaceAlias -notmatch 'vEthernet|WSL|Loopback' } |
        ForEach-Object { Write-Host ("  network ({0}): http://{1}:{2}" -f $_.InterfaceAlias, $_.IPAddress, $port) }
}
