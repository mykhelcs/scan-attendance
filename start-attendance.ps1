Set-Location $PSScriptRoot

Write-Host "Starting Attendance Scanner stack..." -ForegroundColor Cyan
docker compose up -d
if ($LASTEXITCODE -ne 0) {
    Write-Host "Docker Desktop may not be running yet. Open Docker Desktop, wait until it is Running, then run this script again." -ForegroundColor Red
    exit 1
}

Write-Host "Waiting for Server Dashboard & n8n webhooks to be ready..." -ForegroundColor Yellow
$ready = $false
for ($i = 0; $i -lt 30; $i++) {
    try {
        $ocrResp = Invoke-WebRequest -Uri "http://localhost:8000/" -UseBasicParsing -TimeoutSec 2
        $n8nResp = Invoke-WebRequest -Uri "http://localhost:5678/webhook/scanner" -UseBasicParsing -TimeoutSec 2
        if ($ocrResp.StatusCode -eq 200 -and $n8nResp.StatusCode -eq 200) {
            $ready = $true
            break
        }
    } catch {}
    Start-Sleep -Seconds 2
}

if (-not $ready) {
    Write-Host "Services are taking longer than expected. Check 'docker logs n8n-attendance' and 'docker logs local-ocr'." -ForegroundColor Red
    exit 1
}

# Detect Windows Mobile Hotspot IP (192.168.137.1) first, then Wi-Fi IP
$hotspotIp = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -eq '192.168.137.1' } |
    Select-Object -First 1 -ExpandProperty IPAddress)

$wifiIp = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.InterfaceAlias -eq 'Wi-Fi' -and $_.IPAddress -notmatch '^169\.254\.' } |
    Select-Object -First 1 -ExpandProperty IPAddress)

Write-Host ""
Write-Host "=== READY ===" -ForegroundColor Green
Write-Host "Laptop Server Dashboard UI (Events, Table, CSV & Time-Out):" -ForegroundColor Cyan
Write-Host "  http://localhost:8000/" -ForegroundColor White
if ($hotspotIp) {
    Write-Host "Mobile Hotspot URL (open on all 4 phones):" -ForegroundColor Green
    Write-Host "  http://$hotspotIp`:5678/webhook/scanner" -ForegroundColor White
} else {
    Write-Host "Mobile Hotspot is OFF. Turn ON Windows Mobile Hotspot, connect the 4 phones, then open:" -ForegroundColor Yellow
    Write-Host "  http://192.168.137.1:5678/webhook/scanner" -ForegroundColor White
}
if ($wifiIp) {
    Write-Host "Same-Wi-Fi URL (if router allows client-to-client):" -ForegroundColor DarkCyan
    Write-Host "  http://$wifiIp`:5678/webhook/scanner" -ForegroundColor DarkCyan
}
Write-Host ""
