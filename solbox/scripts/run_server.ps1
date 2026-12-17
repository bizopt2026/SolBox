# 솔박스 서버를 실행한다. 서버가 끝나면 10초 뒤 다시 시작한다 (멈춤 신호가 없을 때만).
# 주의: Linux에서 작성되어 실행 검증이 되지 않았습니다. 처음 실행할 때 내용을 확인하세요.
#
# 일반 권한으로만 띄운다 (2026-12-14). 관리자 권한으로 띄운 서버는 포트 관리자 같은 일반 권한 프로그램이 끄지 못하고
# ("액세스가 거부되었습니다"), 그 반복이 남아 서버를 다시 띄웠다. 그래서:
#   - 관리자 권한 PowerShell 에서 실행하면 이유를 알리고 시작하지 않는다 (UAC 를 끈 PC 는 알리고 그대로 시작한다).
#     예외 (2026-12-17): 작업 스케줄러가 로그온 없이 띄운 반복(install_autostart.ps1 -AtStartup, 세션 0)은 RunLevel Limited 로
#     등록해도 Windows 가 관리자 권한을 줄 수 있다 (회사 PC: LastTaskResult 2, 포트 안 열림). 그때는 알리고 그대로 시작한다.
#     이런 서버는 일반 권한 프로그램이 강제로 끝낼 수 없으므로, 서버(python)가 멈춤 신호를 스스로 보고 끝난다 (SOLBOX_STOP_FILE).
#   - 같은 폴더의 반복이 이미 돌고 있으면(작업 스케줄러와 시작 폴더 바로가기가 겹칠 때) 두 번째는 뜨지 않는다.
#   - 끌 때는 scripts\server_control.ps1 -Action Stop 을 쓴다: 멈춤 신호(data\run\stop)를 남기고 서버를 끝내면
#     이 반복도 다시 띄우지 않고 끝난다. 다음 시작 때 멈춤 신호는 지워진다.
param(
    # 파이썬 실행 파일. 가상환경을 쓰면 전체 경로를 넘긴다. 예: -PythonExe C:\Apps\SolBox\solbox\.venv\Scripts\python.exe
    [string]$PythonExe = "python",
    # 콘솔 로그 폴더. 생략하면 <저장소>\data\logs
    [string]$LogDir = ""
)
$ErrorActionPreference = "Stop"

# 저장소 폴더 = 이 스크립트가 있는 scripts 폴더의 상위 폴더
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo

# 콘솔 로그: data\logs\server-console.log (앱 로그는 data\logs\app.log).
# config.toml 의 data_dir 를 바꿨다면 -LogDir 로 맞춘다.
$logDir = if ($LogDir) { $LogDir } else { Join-Path $repo "data\logs" }
$logFile = Join-Path $logDir "server-console.log"
# 반복의 표시 파일: 반복의 PID(run_server.pid)와 멈춤 신호(stop). server_control.ps1 이 같은 경로를 쓴다.
$runDir = Join-Path $repo "data\run"
$pidFile = Join-Path $runDir "run_server.pid"
$stopFile = Join-Path $runDir "stop"

# ---------- 함수 ----------

# 로그 파일에 한 줄 덧붙인다. 다른 프로그램이 같은 파일을 열고 있어도 쓰도록 나눠 쓰기(ReadWrite)로 연다.
function Add-LogLine([string]$Path, [string]$Text) {
    $fs = New-Object System.IO.FileStream($Path, [System.IO.FileMode]::Append, [System.IO.FileAccess]::Write, [System.IO.FileShare]::ReadWrite)
    try {
        $bytes = [System.Text.Encoding]::UTF8.GetBytes($Text + "`r`n")
        $fs.Write($bytes, 0, $bytes.Length)
    } finally {
        $fs.Dispose()
    }
}

# 콘솔과 로그에 남긴다. 로그 파일에 쓸 수 없으면 다른 파일(아래 Select-LogFile)로, 그것도 안 되면 임시 폴더에 남긴다.
function Write-Note([string]$Text) {
    $line = "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] $Text"
    Write-Host $line
    foreach ($path in @($logFile, (Join-Path $env:TEMP "solbox-run_server.log"))) {
        try { Add-LogLine $path $line; return } catch { }
    }
}

# 로그 파일을 열 수 있는지 본다. 못 열면(관리자 권한 서버가 잡고 있거나 권한이 없을 때) 이 반복만의 새 파일 이름을 쓴다.
function Select-LogFile {
    try {
        New-Item -ItemType Directory -Force -Path $script:logDir | Out-Null
        Add-LogLine $script:logFile ""
        return
    } catch {
        $why = $_.Exception.Message
    }
    $other = Join-Path $script:logDir ("server-console-{0}-{1}.log" -f (Get-Date -Format "yyyyMMdd-HHmmss"), $PID)
    try {
        Add-LogLine $other ""
        $script:logFile = $other
    } catch {
        $script:logFile = Join-Path $env:TEMP ("solbox-server-console-{0}.log" -f $PID)
    }
    Write-Note "콘솔 로그 파일을 열 수 없어 이 파일에 대신 씁니다: $($script:logFile) (원인: $why). 관리자 권한으로 띄운 솔박스가 아직 돌고 있으면 그 파일을 잡고 있을 수 있어요."
}

# 지금 PowerShell 이 관리자 권한(높은 권한)으로 돌고 있는가.
function Test-Elevated {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    return (New-Object Security.Principal.WindowsPrincipal($identity)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

# UAC(사용자 계정 컨트롤)가 켜져 있는가. 꺼진 PC 는 관리자 계정의 모든 프로그램이 관리자 권한이라 일반 권한으로 띄울 방법이 없다.
function Test-UacOn {
    $v = Get-ItemProperty -Path "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System" -Name EnableLUA -ErrorAction SilentlyContinue
    return ($null -eq $v) -or ($v.EnableLUA -ne 0)
}

# 로그온 없이 도는가: 작업 스케줄러의 "사용자의 로그온 여부에 관계없이 실행" 작업은 세션 0 에서 돈다 (사람이 연 창은 1 이상).
function Test-NoLogonSession {
    return ([System.Diagnostics.Process]::GetCurrentProcess().SessionId -eq 0)
}

# config.toml 의 port (없으면 8443). python 과 같은 순서로 찾는다: SOLBOX_CONFIG → 저장소의 config.toml.
function Get-ConfiguredPort {
    $cfg = if ($env:SOLBOX_CONFIG) { $env:SOLBOX_CONFIG } else { Join-Path $repo "config.toml" }
    if (Test-Path $cfg) {
        foreach ($line in (Get-Content -Path $cfg -Encoding UTF8)) {
            if ($line -match '^\s*port\s*=\s*(\d+)\s*(#.*)?$') { return [int]$Matches[1] }
        }
    }
    return 8443
}

# 그 포트를 듣고 있는 프로그램 (없으면 $null).
function Get-PortOwner([int]$Port) {
    $c = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -eq $c) { return $null }
    $p = Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue
    return [pscustomobject]@{ Id = $c.OwningProcess; Name = $(if ($p) { $p.ProcessName } else { "알 수 없음" }) }
}

# 이 저장소 폴더의 반복은 PC 전체에서 하나만: 이름 있는 뮤텍스(Global\)를 잡는다. 이미 누가 잡고 있으면 $null.
# 다른 권한(관리자)의 반복이 만든 뮤텍스는 열 권한이 없어 UnauthorizedAccess 가 난다: 그것도 "이미 돌고 있음" 이다.
function Enter-SingleRun {
    $sha = [System.Security.Cryptography.SHA256]::Create()
    $hash = ($sha.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($repo.ToLowerInvariant())) | ForEach-Object { $_.ToString("x2") }) -join ""
    $name = "Global\SolBox-run_server-" + $hash.Substring(0, 16)
    try {
        $m = New-Object System.Threading.Mutex($false, $name)
    } catch [System.UnauthorizedAccessException] {
        return $null
    }
    try {
        $got = $m.WaitOne(0)
    } catch [System.Threading.AbandonedMutexException] {
        $got = $true   # 앞 반복이 강제로 끝나 남긴 뮤텍스: 이제 우리 것
    }
    if (-not $got) { $m.Dispose(); return $null }
    return $m
}

# 시험(Windows CI)에서 함수만 불러 쓸 때: SOLBOX_RUN_SERVER_LIB=1 로 점 소싱하면 여기서 멈춘다.
if ($env:SOLBOX_RUN_SERVER_LIB -eq "1") { return }

# ---------- 시작 전 확인 ----------

Select-LogFile

if (Test-Elevated) {
    if (-not (Test-UacOn)) {
        Write-Note "알림: 이 PC 는 UAC 가 꺼져 있어 일반 권한으로 띄울 수 없어요. 관리자 권한 그대로 시작합니다 (포트 관리자로 끄지 못할 수 있어요)."
    } elseif (Test-NoLogonSession) {
        Write-Note "알림: 작업 스케줄러가 로그온 없이(부팅 때 시작, -AtStartup) 띄운 반복이에요. Windows 가 이 방식에는 관리자 권한을 줄 수 있어 그대로 시작합니다."
        Write-Note "이 서버는 포트 관리자의 강제 종료로는 끌 수 없어요. 끌 때는 server_control.ps1 -Action Stop 을 쓰세요: 멈춤 신호를 보면 서버가 스스로 끝나요."
    } else {
        Write-Note "솔박스를 시작하지 않았습니다: 이 PowerShell 은 '관리자 권한으로 실행' 되어 있어요."
        Write-Note "관리자 권한으로 띄운 서버는 포트 관리자 같은 일반 프로그램이 끄거나 다시 시작할 수 없습니다 (액세스가 거부됨)."
        Write-Note "PowerShell 을 보통으로(관리자 아님) 새로 열어 실행하거나, 작업 스케줄러로 시작하세요: Start-ScheduledTask -TaskName SolutionBox"
        exit 2
    }
}

$mutex = Enter-SingleRun
if ($null -eq $mutex) {
    Write-Note "솔박스를 시작하지 않았습니다: 이 폴더($repo)의 솔박스 실행 반복이 이미 돌고 있어요 (작업 스케줄러·시작 폴더 바로가기가 겹치거나, 관리자 권한으로 띄운 반복이 남아 있을 수 있어요)."
    Write-Note "상태 보기: powershell -ExecutionPolicy Bypass -File .\scripts\server_control.ps1 -Action Status"
    exit 3
}

$port = Get-ConfiguredPort
$owner = Get-PortOwner $port
if ($owner) {
    Write-Note "솔박스를 시작하지 않았습니다: 포트 $port 를 이미 다른 프로그램이 쓰고 있어요 (PID $($owner.Id), $($owner.Name)). 그 프로그램을 끈 뒤 다시 시작하세요."
    $mutex.ReleaseMutex(); $mutex.Dispose()
    exit 4
}

New-Item -ItemType Directory -Force -Path $runDir | Out-Null
# 새로 시작한다 = 켜 두고 싶다는 뜻: 지난번 멈춤 신호는 지운다 (폴더를 옮길 때 같이 복사된 옛 신호도 여기서 지워진다).
Remove-Item -Force -Path $stopFile -ErrorAction SilentlyContinue
# PID 파일: 첫 줄 반복 PID, 둘째 줄 이 폴더. server_control.ps1 이 둘째 줄로 다른 폴더에서 복사된 옛 파일을 가려낸다 (2026-12-17).
Set-Content -Path $pidFile -Value @("$PID", $repo) -Encoding UTF8

# 파이썬 출력을 UTF-8 로 맞춘다
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

# 이 스크립트가 서버를 시작했다는 표시: 서버가 끝나면 아래 반복문이 다시 띄워 주므로 관리 > 시스템의 "지금 업데이트"가 서버를 끝내 다시 시작시킬 수 있다.
# 이 표시가 없으면(python -m app 을 직접 실행) 업데이트 버튼은 막힌다. 반드시 python 을 시작하기 전에 둔다.
$env:SOLBOX_SUPERVISED = "1"
# 서버(python)가 이 멈춤 신호를 1초마다 보고 스스로 끝난다 (app/update.py start_stop_watch): 강제로 끝낼 권한이 없을 때도 끌 수 있게.
$env:SOLBOX_STOP_FILE = $stopFile

$waitingFor = $null
try {
    while ($true) {
        if (Test-Path $stopFile) { Write-Note "멈춤 신호가 있어 다시 시작하지 않고 끝냅니다."; break }
        # 로그가 10MB 를 넘으면 시작할 때마다 server-console.log.1 로 옮긴다 (이전 .1 은 덮어쓴다)
        if ((Test-Path $logFile) -and ((Get-Item $logFile).Length -gt 10MB)) {
            try { Move-Item -Force -Path $logFile -Destination "$logFile.1" } catch { Write-Note "로그를 옮기지 못해 그대로 이어 씁니다: $($_.Exception.Message)" }
        }
        $owner = Get-PortOwner $port
        if ($owner) {
            # 같은 내용은 한 번만 적는다 (10초마다 쌓이지 않게)
            if ($waitingFor -ne $owner.Id) { Write-Note "포트 $port 를 다른 프로그램이 쓰고 있어 비기를 기다립니다 (PID $($owner.Id), $($owner.Name))." }
            $waitingFor = $owner.Id
        } else {
            $waitingFor = $null
            Write-Note "서버를 시작합니다 (반복 PID $PID, 포트 $port)."
            # 표준 출력과 오류를 한 파일에 덧붙인다. 파이썬이 UTF-8 로 쓰므로 그대로 이어 붙인다.
            & cmd.exe /c "`"$PythonExe`" -m app >> `"$logFile`" 2>&1"
            $code = $LASTEXITCODE
            if (Test-Path $stopFile) { Write-Note "서버가 끝났습니다 (종료 코드 $code). 멈춤 신호가 있어 다시 시작하지 않습니다."; break }
            Write-Note "서버가 끝났습니다 (종료 코드 $code). 10초 뒤 다시 시작합니다."
        }
        # 10초를 1초씩 기다리며 멈춤 신호를 본다
        for ($i = 0; $i -lt 10; $i++) {
            if (Test-Path $stopFile) { break }
            Start-Sleep -Seconds 1
        }
    }
} finally {
    Remove-Item -Force -Path $pidFile -ErrorAction SilentlyContinue
    try { $mutex.ReleaseMutex() } catch { }
    $mutex.Dispose()
}
exit 0
