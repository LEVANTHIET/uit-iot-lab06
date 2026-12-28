param(
    [Parameter(Mandatory = $false)]
    [string]$HostIp = "",

    [Parameter(Mandatory = $false)]
    [switch]$SkipSmoke
)

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $projectRoot "docker\docker-compose.yml"

function Resolve-LanHostIp {
    param([string]$ExplicitIp)
    if (-not [string]::IsNullOrWhiteSpace($ExplicitIp)) {
        return $ExplicitIp.Trim()
    }
    $candidates = @(
        Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object {
            $_.IPAddress -notlike "127.*" -and
            $_.IPAddress -notlike "169.254.*" -and
            $_.InterfaceAlias -notmatch "vEthernet|WSL|Docker|VirtualBox|VMware|Loopback"
        }
    )
    $wifiIp = $candidates | Where-Object { $_.InterfaceAlias -match "Wi-Fi|Wireless|WLAN" } | Select-Object -First 1 -ExpandProperty IPAddress
    if ($wifiIp) { return $wifiIp }

    $defaultRoute = Get-NetRoute -DestinationPrefix "0.0.0.0/0" -AddressFamily IPv4 -ErrorAction SilentlyContinue | Sort-Object RouteMetric | Select-Object -First 1
    if ($defaultRoute) {
        $routeIp = ($candidates | Where-Object { $_.InterfaceIndex -eq $defaultRoute.InterfaceIndex } | Select-Object -First 1 -ExpandProperty IPAddress)
        if ($routeIp) { return $routeIp }
    }

    $anyIp = $candidates | Select-Object -First 1 -ExpandProperty IPAddress
    if ($anyIp) { return $anyIp }
    throw "Không tìm thấy IPv4 LAN/Hotspot hợp lệ trên máy PC. Hãy truyền thủ công qua -HostIp."
}

$resolvedIp = Resolve-LanHostIp -ExplicitIp $HostIp
Write-Host "=== [HOTSPOT / LAN KAFKA] IP máy PC được chọn: $resolvedIp ===" -ForegroundColor Cyan

$fwMatch = Get-NetFirewallPortFilter -Protocol TCP -ErrorAction SilentlyContinue | Where-Object { $_.LocalPort -eq "9092" }
$fwEnabled = $false
foreach ($item in $fwMatch) {
    $rule = Get-NetFirewallRule -AssociatedNetFirewallPortFilter $item -ErrorAction SilentlyContinue | Where-Object {
        $_.Direction -eq "Inbound" -and $_.Enabled -eq "True" -and $_.Action -eq "Allow"
    }
    if ($rule) { $fwEnabled = $true; break }
}
if (-not $fwEnabled) {
    Write-Host "[CẢNH BÁO FIREWALL] Chưa thấy rule Inbound TCP 9092 trên Windows Firewall." -ForegroundColor Yellow
    Write-Host "Nếu Raspberry Pi 4 kết nối từ Hotspot bị timeout, mở PowerShell Admin và chạy:" -ForegroundColor Yellow
    Write-Host '  New-NetFirewallRule -DisplayName "UIT Lab06 Kafka 9092" -Direction Inbound -Protocol TCP -LocalPort 9092 -Action Allow' -ForegroundColor White
}

$env:KAFKA_HOST = $resolvedIp
Write-Host "-> Đang dừng êm container kafka (giải phóng Zookeeper ephemeral node)..." -ForegroundColor DarkCyan
docker compose -f $composeFile stop -t 15 kafka | Out-Null
Write-Host "-> Đang khởi động lại kafka với Dual Listeners (INTERNAL:29092 / EXTERNAL:${resolvedIp}:9092)..." -ForegroundColor DarkCyan
docker compose -f $composeFile up -d zookeeper kafka
if ($LASTEXITCODE -ne 0) { exit 1 }

Start-Sleep -Seconds 8
if (-not $SkipSmoke) {
    Write-Host "-> Đang kiểm thử kết nối Kafka qua ${resolvedIp}:9092..." -ForegroundColor DarkCyan
    python -m edge.kafka_smoke --bootstrap "${resolvedIp}:9092" --timeout 20
    if ($LASTEXITCODE -ne 0) { exit 1 }
}

Write-Host "`n[SẴN SÀNG KẾT NỐI HOTSPOT]" -ForegroundColor Green
Write-Host "1) Chạy Recognition Server trên máy PC (cổng nội bộ cố định 29092):" -ForegroundColor Cyan
Write-Host "   python -m cloud.recognition_server --bootstrap 127.0.0.1:29092 --tb-url http://localhost:9090 --mode facenet --cooldown 60 --max-attempts 5" -ForegroundColor White
Write-Host "2) Chạy Pi Camera (CSI cáp dẹt / USB) Client trên Raspberry Pi 4 (qua IP Hotspot $resolvedIp):" -ForegroundColor Cyan
Write-Host "   .venv/bin/python -m edge.camera_client --bootstrap ${resolvedIp}:9092 --use-camera --interactive --timeout 90" -ForegroundColor White
