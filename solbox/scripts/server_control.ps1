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

# run_server.ps1 반복의 PID (돌고 있지 않으면 $null)
function Get-LoopId {
    if (-not (Test-Path $pidFile)) { return $null }
    $id = 0
    if (-not [int]::TryParse(((Get-Content -Path $pidFile -Raw) -as [string]).Trim(), [ref]$id)) { return $null }
    $p = Get-Process -Id $id -ErrorAction SilentlyContinue
    if ($null -eq $p -or $p.ProcessName -notmatch '^(powershell|pwsh)$') { return $null }
    return $id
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

# 어떤 프로세스와 그 아래 자식을 모두 끝낸다. 끝내지 못하면(관리자 권한으로 띄운 것) 이유를 알린다.
function Stop-Tree([int]$Id, [string]$What) {
    # 오류 줄을 cmd 안에서 합친다 (PowerShell 5.1 은 바깥 2>&1 의 오류 줄을 $ErrorActionPreference Stop 으로 멈춘다)
    $out = & cmd.exe /c "taskkill.exe /PID $Id /T /F 2>&1"
    if ($LASTEXITCODE -ne 0 -and (Get-Process -Id $Id -ErrorAction SilentlyContinue)) {
        Write-Host "$What (PID $Id) 을 끝내지 못했어요: $out" -ForegroundColor Red
        Write-Host "관리자 권한으로 띄운 서버이면 일반 권한으로는 끌 수 없어요. 운영가이드 '서버를 일반 권한으로 다시 띄우기' 를 따라 주세요." -ForegroundColor Yellow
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
    $ok = $true
    if ($loop) {
        # 반복 아래의 cmd·python 만 먼저 끝낸다: 반복은 멈춤 신호를 보고 스스로 끝난다 (작업 스케줄러에는 정상 끝남으로 남는다)
        $children = @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$loop" -ErrorAction SilentlyContinue | Where-Object { $_.Name -in @("cmd.exe", "python.exe", "pythonw.exe") })
        foreach ($c in $children) { if (-not (Stop-Tree ([int]$c.ProcessId) "서버")) { $ok = $false } }
        $deadline = (Get-Date).AddSeconds(20)
        while ((Get-Date) -lt $deadline -and (Get-Process -Id $loop -ErrorAction SilentlyContinue)) { Start-Sleep -Seconds 1 }
        if (Get-Process -Id $loop -ErrorAction SilentlyContinue) {
            if (-not (Stop-Tree $loop "실행 반복")) { $ok = $false }
        }
    }
    foreach ($other in (Get-OtherLoops $loop)) {
        if (-not (Stop-Tree $other "PID 파일 없이 도는 실행 반복")) { $ok = $false }
    }
    $owner = Get-PortOwner $port
    if ($owner) {
        # 반복 없이 직접 띄운 서버이거나 반복 표시가 없을 때: 포트를 쥔 프로그램을 끝낸다
        if (-not (Stop-Tree $owner.Id "포트 $port 를 쓰는 프로그램($($owner.Name))")) { $ok = $false }
    }
    if ($ok -and (Wait-Port $false)) {
        Write-Host "솔박스를 껐어요 (포트 $port 닫힘). 다시 켤 때까지 자동으로 다시 시작하지 않아요."
        return $true
    }
    Write-Host "솔박스를 다 끄지 못했어요. 상태: -Action Status" -ForegroundColor Red
    return $false
}

function Invoke-Start {
    Remove-Item -Force -Path $stopFile -ErrorAction SilentlyContinue
    if (Get-LoopId) {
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
