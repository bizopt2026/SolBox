# 솔박스 서버를 켜고, 끄고, 다시 시작하고, 상태를 본다 (포트 관리자·사람 모두 이 스크립트를 쓴다). 관리자 권한이 필요 없다.
# 주의: Linux에서 작성되어 실행 검증이 되지 않았습니다. 처음 실행할 때 내용을 확인하세요.
#
#   -Action Stop    멈춤 신호(data\run\stop)를 남기고 서버를 끝낸다. run_server.ps1 반복도 다시 띄우지 않고 끝난다.
#   -Action Start   멈춤 신호를 지우고 작업 스케줄러 작업(기본 SolutionBox)을 시작한다. 작업이 없으면 run_server.ps1 을 창 없이 띄운다.
#   -Action Restart Stop 다음 Start.
#   -Action Status  반복·서버·포트 상태를 보여 준다.
# 포트 관리자에 등록할 명령 예 (끄기·켜기·재시작):
#   powershell -NoProfile -ExecutionPolicy Bypass -File C:\Apps\SolBox\solbox\scripts\server_control.ps1 -Action Stop
# 서버 시작은 DB 확인·이관이 끝나야 포트가 열린다. 업데이트 뒤 첫 시작은 오래 걸릴 수 있어 기본으로 180초까지 기다린다.
param(
    [Parameter(Mandatory = $true)][ValidateSet("Start", "Stop", "Restart", "Status")][string]$Action,
    [ValidatePattern('^[A-Za-z0-9_-]+$')][string]$TaskName = "SolutionBox",   # install_autostart.ps1 의 작업 이름
    [string]$PythonExe = "python",                                           # 작업이 없을 때 run_server.ps1 에 넘길 파이썬
    [ValidateRange(5, 1800)][int]$WaitSeconds = 180                          # 포트가 열리거나 닫히길 기다리는 최대 시간
)
$ErrorActionPreference = "Stop"

$repo = Split-Path -Parent $PSScriptRoot
$runServer = Join-Path $PSScriptRoot "run_server.ps1"
$runDir = Join-Path $repo "data\run"
$pidFile = Join-Path $runDir "run_server.pid"
$stopFile = Join-Path $runDir "stop"

# run_server.ps1 의 함수(포트 찾기 등)를 같이 쓴다
# (점 소싱은 이 스크립트 범위에서 돌므로 -PythonExe 를 그대로 넘겨 기본값으로 덮이지 않게 한다)
$env:SOLBOX_RUN_SERVER_LIB = "1"
. $runServer -PythonExe $PythonExe
$env:SOLBOX_RUN_SERVER_LIB = $null
$port = Get-ConfiguredPort

# 그 PowerShell 의 명령줄이 이 폴더의 run_server.ps1 반복인가.
# 명령줄을 읽을 수 없으면(관리자 권한 프로세스) 판단하지 않고 이 폴더의 것으로 본다.
# 다른 폴더의 전체 경로(C:\...\scripts\run_server.ps1)거나 run_server.ps1 이 아예 없으면 이 폴더의 반복이 아니다.
function Test-OurLoopCommand([string]$CommandLine) {
    if (-not $CommandLine) { return $true }
    $c = $CommandLine.ToLowerInvariant()
    if ($c.Contains($runServer.ToLowerInvariant())) { return $true }
    if (-not $c.Contains("run_server.ps1")) { return $false }
    if ($c -match '[a-z]:\\[^"]*\\scripts\\run_server\.ps1') { return $false }
    return $true
}

# run_server.ps1 반복의 PID (돌고 있지 않으면 $null).
# 폴더를 옮길 때(robocopy 등) 옛 폴더의 PID 파일이 같이 복사되면 그 PID 가 옛 폴더의 반복이나 상관없는 PowerShell 일 수 있다 (2026-12-17):
# PID 파일 둘째 줄(이 폴더)이 다르거나, 그 프로세스의 명령줄이 이 폴더의 run_server.ps1 이 아니면 이 폴더의 반복으로 보지 않는다.
function Get-LoopId {
    if (-not (Test-Path $pidFile)) { return $null }
    $lines = @(Get-Content -Path $pidFile -ErrorAction SilentlyContinue | ForEach-Object { "$_".Trim() } | Where-Object { $_ })
    if ($lines.Count -lt 1) { return $null }
    $id = 0
    if (-not [int]::TryParse($lines[0], [ref]$id)) { return $null }
    if ($lines.Count -ge 2 -and $lines[1].ToLowerInvariant() -ne $repo.ToLowerInvariant()) { return $null }
    $p = Get-Process -Id $id -ErrorAction SilentlyContinue
    if ($null -eq $p -or $p.ProcessName -notmatch '^(powershell|pwsh)$') { return $null }
    $cmd = (Get-CimInstance Win32_Process -Filter "ProcessId=$id" -ErrorAction SilentlyContinue).CommandLine
    if (-not (Test-OurLoopCommand $cmd)) { return $null }
    return $id
}

# 다른 폴더(옮기기 전 옛 폴더, 베타)의 솔박스 반복: 명령줄에 run_server.ps1 이 있지만 이 폴더의 것이 아닌 PowerShell.
# Stop 은 건드리지 않는다 (그 폴더의 server_control.ps1 -Action Stop 으로 끈다). Status 에서 알리기만 한다.
function Get-LoopsElsewhere {
    return @(Get-CimInstance Win32_Process -Filter "Name='powershell.exe' OR Name='pwsh.exe'" -ErrorAction SilentlyContinue | Where-Object {
        $_.ProcessId -ne $PID -and $_.CommandLine -and $_.CommandLine.ToLowerInvariant().Contains("run_server.ps1") -and -not (Test-OurLoopCommand $_.CommandLine)
    } | ForEach-Object { [pscustomobject]@{ Id = [int]$_.ProcessId; CommandLine = $_.CommandLine } })
}

# PID 파일 없이 도는 이 폴더의 반복 (2026-12-14 이전 run_server.ps1 이 띄운 것, 관리자 권한 창에서 띄운 것).
# 명령줄에 이 폴더의 run_server.ps1 전체 경로가 든 PowerShell 만 고른다 (다른 폴더의 베타 서버는 건드리지 않는다).
# 관리자 권한 프로세스의 명령줄은 일반 권한으로 읽을 수 없어 빠진다: 그때는 관리자 PowerShell 에서 이 스크립트를 실행한다.
function Get-OtherLoops([object]$Known) {
    $needle = $runServer.ToLowerInvariant()
    return @(Get-CimInstance Win32_Process -Filter "Name='powershell.exe' OR Name='pwsh.exe'" -ErrorAction SilentlyContinue | Where-Object {
        $_.ProcessId -ne $PID -and $_.ProcessId -ne $Known -and $_.CommandLine -and $_.CommandLine.ToLowerInvariant().Contains($needle)
    } | ForEach-Object { [int]$_.ProcessId })
}

# 어떤 프로세스와 그 아래 자식을 모두 끝낸다. 끝내지 못하면(관리자 권한으로 띄운 것) 알리고 $false.
# 끝내지 못해도 멈춤 신호는 이미 남겼다: 2026-12-17 뒤의 서버는 그 신호를 보고 스스로 끝나므로 Invoke-Stop 이 포트가 닫히길 기다린다.
function Stop-Tree([int]$Id, [string]$What) {
    # 오류 줄을 cmd 안에서 합친다 (PowerShell 5.1 은 바깥 2>&1 의 오류 줄을 $ErrorActionPreference Stop 으로 멈춘다)
    $out = & cmd.exe /c "taskkill.exe /PID $Id /T /F 2>&1"
    if ($LASTEXITCODE -ne 0 -and (Get-Process -Id $Id -ErrorAction SilentlyContinue)) {
        Write-Host "$What (PID $Id) 을 바로 끝내지 못했어요 (권한이 달라요: $out). 멈춤 신호를 보고 스스로 끝나길 기다려요." -ForegroundColor Yellow
        return $false
    }
    return $true
}

function Wait-Port([bool]$Open) {
    $deadline = (Get-Date).AddSeconds($WaitSeconds)
    while ((Get-Date) -lt $deadline) {
        $isOpen = $null -ne (Get-PortOwner $port)
        if ($isOpen -eq $Open) { return $true }
        Start-Sleep -Seconds 2
    }
    return $false
}

function Invoke-Stop {
    New-Item -ItemType Directory -Force -Path $runDir | Out-Null
    Set-Content -Path $stopFile -Value (Get-Date -Format "yyyy-MM-dd HH:mm:ss") -Encoding ASCII
    $loop = Get-LoopId
    $denied = $false   # 권한이 달라 강제로 끝내지 못한 것이 있다 (부팅 때 시작 작업이 관리자 권한으로 띄운 서버 등)
    if ($loop) {
        # 반복 아래의 cmd·python 만 먼저 끝낸다: 반복은 멈춤 신호를 보고 스스로 끝난다 (작업 스케줄러에는 정상 끝남으로 남는다)
        $children = @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$loop" -ErrorAction SilentlyContinue | Where-Object { $_.Name -in @("cmd.exe", "python.exe", "pythonw.exe") })
        foreach ($c in $children) { if (-not (Stop-Tree ([int]$c.ProcessId) "서버")) { $denied = $true } }
        # 강제로 못 끝냈으면 서버가 멈춤 신호를 보고 끝나기까지(얌전한 종료 최대 약 25초) 더 기다린다
        $deadline = (Get-Date).AddSeconds($(if ($denied) { 60 } else { 20 }))
        while ((Get-Date) -lt $deadline -and (Get-Process -Id $loop -ErrorAction SilentlyContinue)) { Start-Sleep -Seconds 1 }
        if (Get-Process -Id $loop -ErrorAction SilentlyContinue) {
            if (-not (Stop-Tree $loop "실행 반복")) { $denied = $true }
        }
    }
    foreach ($other in (Get-OtherLoops $loop)) {
        if (-not (Stop-Tree $other "PID 파일 없이 도는 실행 반복")) { $denied = $true }
    }
    $owner = Get-PortOwner $port
    if ($owner) {
        # 반복 없이 직접 띄운 서버이거나 반복 표시가 없을 때: 포트를 쥔 프로그램을 끝낸다
        if (-not (Stop-Tree $owner.Id "포트 $port 를 쓰는 프로그램($($owner.Name))")) { $denied = $true }
    }
    if (Wait-Port $false) {
        Write-Host "솔박스를 껐어요 (포트 $port 닫힘). 다시 켤 때까지 자동으로 다시 시작하지 않아요."
        return $true
    }
    Write-Host "솔박스를 다 끄지 못했어요. 상태: -Action Status" -ForegroundColor Red
    if ($denied) {
        Write-Host "관리자 권한으로 띄운 2026-12-17 이전 서버는 멈춤 신호를 보지 않아요. 운영가이드 '서버를 일반 권한으로 다시 띄우기' 를 따라 주세요." -ForegroundColor Yellow
    }
    return $false
}

function Invoke-Start {
    Remove-Item -Force -Path $stopFile -ErrorAction SilentlyContinue
    $loopId = Get-LoopId
    # 이 폴더의 반복이 아닌 PID 파일(옮길 때 같이 복사된 옛 파일 등)은 지운다: 새 반복이 시작할 때 다시 쓴다
    if (-not $loopId -and (Test-Path $pidFile)) { Remove-Item -Force -Path $pidFile -ErrorAction SilentlyContinue }
    if ($loopId) {
        Write-Host "솔박스 실행 반복이 이미 돌고 있어요. 포트가 열리길 기다립니다."
    } elseif (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Start-ScheduledTask -TaskName $TaskName -ErrorAction Stop
        Write-Host "작업 스케줄러의 '$TaskName' 을 시작했어요."
    } else {
        $arg = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$runServer`" -PythonExe `"$PythonExe`""
        Start-Process -FilePath "powershell.exe" -ArgumentList $arg -WorkingDirectory $repo -WindowStyle Hidden | Out-Null
        Write-Host "작업 스케줄러 작업이 없어 run_server.ps1 을 창 없이 띄웠어요."
    }
    if (Wait-Port $true) {
        Write-Host "솔박스가 켜졌어요 (포트 $port)."
        return $true
    }
    Write-Host "$WaitSeconds 초 안에 포트 $port 가 열리지 않았어요. data\logs\server-console.log 와 app.log 끝부분을 보세요." -ForegroundColor Red
    return $false
}

function Show-Status {
    $loop = Get-LoopId
    $owner = Get-PortOwner $port
    Write-Host "실행 반복: $(if ($loop) { "돌고 있음 (PID $loop)" } else { '없음' })"
    Write-Host "포트 ${port}: $(if ($owner) { "열림 (PID $($owner.Id), $($owner.Name))" } else { '닫힘' })"
    $others = Get-OtherLoops $loop
    if ($others.Count -gt 0) { Write-Host "PID 파일 없이 도는 실행 반복: $($others -join ', ') (Stop 이 함께 끝냅니다)" -ForegroundColor Yellow }
    if (-not $loop -and (Test-Path $pidFile)) { Write-Host "PID 파일이 이 폴더의 반복을 가리키지 않아요 (폴더를 옮길 때 같이 복사된 옛 파일일 수 있어요. 다음 Start 가 지웁니다)." -ForegroundColor Yellow }
    foreach ($e in (Get-LoopsElsewhere)) {
        Write-Host "다른 폴더의 솔박스 실행 반복 (옛 폴더·베타): PID $($e.Id) $($e.CommandLine)" -ForegroundColor Yellow
        Write-Host "  이 반복은 python 을 끝내도 10초 뒤 다시 띄워요. 끄려면 그 폴더의 server_control.ps1 -Action Stop 을 쓰세요." -ForegroundColor Yellow
    }
    Write-Host "멈춤 신호: $(if (Test-Path $stopFile) { '있음 (다시 켤 때 지워짐)' } else { '없음' })"
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($task) { Write-Host "작업 '$TaskName': $($task.State), 권한 $($task.Principal.RunLevel)" } else { Write-Host "작업 '$TaskName': 등록 안 됨" }
    $elevated = @(Get-Process -Name powershell, pwsh, python -ErrorAction SilentlyContinue | Where-Object { $_.Id -ne $PID } | Where-Object {
        try { $null = $_.Handle; $false } catch { $true }   # 일반 권한으로 열 수 없으면 관리자 권한(또는 다른 계정) 프로세스
    })
    if ($elevated.Count -gt 0) {
        Write-Host ("일반 권한으로 열 수 없는 PowerShell·Python: " + (($elevated | ForEach-Object { "$($_.ProcessName) $($_.Id)" }) -join ", ")) -ForegroundColor Yellow
    }
}

switch ($Action) {
    "Stop" { if (-not (Invoke-Stop)) { exit 1 } }
    "Start" { if (-not (Invoke-Start)) { exit 1 } }
    "Restart" { if (-not (Invoke-Stop)) { exit 1 }; if (-not (Invoke-Start)) { exit 1 } }
    "Status" { Show-Status }
}
