# 작업 스케줄러에 "SolutionBox" 작업을 등록한다.
#   기본: 현재 Windows 계정으로 로그온할 때 서버를 시작한다 (로그온하지 않으면 켜지지 않고, 로그오프하면 꺼진다).
#   -AtStartup: PC 가 켜질 때 로그온 없이 서버를 시작한다 ("사용자의 로그온 여부에 관계없이 실행").
#               서버 계정의 비밀번호를 한 번 물어 작업 스케줄러에 맡긴다 (이 스크립트는 비밀번호를 파일에 쓰지 않는다).
#               그 계정의 비밀번호를 바꾸면 이 스크립트를 -AtStartup 으로 다시 실행해야 한다.
# (Claude CLI 로그인이 Windows 계정별이므로 서비스 계정이 아니라 Claude CLI 에 로그인한 계정으로 돌린다.)
# 주의: Linux에서 작성되어 실행 검증이 되지 않았습니다. 처음 실행할 때 내용을 확인하세요.
param(
    [switch]$Remove,                  # 등록한 작업을 삭제한다
    [switch]$AtStartup,               # 로그온 없이 PC 부팅 때 시작한다 (서버 계정 비밀번호를 묻는다)
    [string]$PythonExe = "python",    # run_server.ps1 에 넘길 파이썬 실행 파일
    # 작업 이름. 한 PC 에 운영·베타 솔박스를 함께 둘 때 베타 폴더에서는 다른 이름을 준다 (예: -TaskName SolutionBoxBeta).
    # 같은 이름으로 등록하면 운영 서버의 자동 시작 작업을 덮어쓴다 (운영가이드 14장).
    [ValidatePattern('^[A-Za-z0-9_-]+$')][string]$TaskName = "SolutionBox"
)
$ErrorActionPreference = "Stop"

$taskName = $TaskName

# 작업 스케줄러 명령(Register-ScheduledTask 등)은 모듈 함수라 위 $ErrorActionPreference 가 닿지 않는다:
# "액세스가 거부되었습니다" 가 나도 다음 줄로 넘어가 "등록했습니다" 를 찍었다. 그래서 각 호출에 -ErrorAction Stop 을 직접 붙이고,
# 등록이 실패하면 아래 안내를 보이고 멈춘다.
function Fail-Register($err) {
    Write-Host ""
    Write-Host "작업을 등록하지 못했습니다. 기존 작업은 그대로입니다: $($err.Exception.Message)" -ForegroundColor Red
    Write-Host "'액세스가 거부되었습니다' 이면 PowerShell 을 '관리자 권한으로 실행' 으로 새로 열고, 저장소 폴더로 이동한 뒤 같은 명령을 다시 실행하세요." -ForegroundColor Yellow
    Write-Host "비밀번호 창의 사용자 이름은 서버 계정(Claude CLI 에 로그인한 계정)으로 둡니다. 관리자 권한을 받을 수 없으면 PC 담당자에게 요청하세요." -ForegroundColor Yellow
    exit 1
}

if ($Remove) {
    # 작업이 없어도 오류로 끝내지 않는다
    if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction Stop
        Write-Host "작업 '$taskName' 을 삭제했습니다."
    } else {
        Write-Host "작업 '$taskName' 이 등록되어 있지 않습니다. 할 일이 없습니다."
    }
    return
}

$script = Join-Path $PSScriptRoot "run_server.ps1"
if (-not (Test-Path $script)) { throw "run_server.ps1 을 찾을 수 없습니다: $script" }
$user = "$env:USERDOMAIN\$env:USERNAME"

# 창을 숨기고 실행한다
$arg = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`" -PythonExe `"$PythonExe`""
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arg -WorkingDirectory (Split-Path -Parent $PSScriptRoot)
# -MultipleInstances IgnoreNew: 이미 돌고 있으면 두 번째로 띄우지 않는다 (포트 충돌 방지).
# -StartWhenAvailable: 정해진 때를 놓쳤으면 가능해지는 대로 시작한다.
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew -StartWhenAvailable

if ($AtStartup) {
    # 부팅 때 시작: 네트워크가 올라올 시간을 조금 둔다 (그 사이 실패해도 run_server.ps1 이 10초마다 다시 띄운다).
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $trigger.Delay = "PT1M"
    Write-Host "서버를 실행할 계정(Claude CLI 에 로그인한 계정)의 Windows 비밀번호를 입력하세요."
    $cred = Get-Credential -UserName $user -Message "솔박스 서버를 실행할 Windows 계정 (로그온 없이 부팅 때 시작)"
    if (-not $cred) { throw "계정 정보를 입력하지 않아 등록하지 않았습니다." }
    $runAs = $cred.UserName
    $plain = $cred.GetNetworkCredential().Password
    try {
        # -User/-Password 로 등록하면 "사용자의 로그온 여부에 관계없이 실행" 이 된다 (비밀번호는 작업 스케줄러가 보관).
        Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger `
            -Settings $settings -User $runAs -Password $plain -RunLevel Limited -Force -ErrorAction Stop | Out-Null
    } catch {
        $plain = $null
        Fail-Register $_
    } finally {
        $plain = $null
    }
    Write-Host "작업 '$taskName' 을 등록했습니다. PC 가 켜지면 로그온하지 않아도 1분 뒤 $runAs 계정으로 서버가 시작됩니다."
    Write-Host "로그오프해도 서버는 계속 돕니다. $runAs 의 비밀번호를 바꾸면 이 명령을 다시 실행하세요."
    # 2026-12-17 회사 PC: -RunLevel Limited 로 등록해도 로그온 없이 도는 작업은 Windows 가 관리자 권한을 줄 수 있다.
    # run_server.ps1 이 그 경우(세션 0)를 알고 그대로 시작하며, 끄기는 멈춤 신호로 한다 (포트 관리자의 강제 종료는 안 될 수 있다).
    Write-Host "이 방식은 Windows 가 서버를 관리자 권한으로 띄울 수 있어요. 끌 때는 포트 관리자의 강제 종료 대신 server_control.ps1 -Action Stop 을 쓰세요."
    Write-Host "다른 폴더(옮기기 전 옛 폴더)에서 이미 돌고 있던 서버는 이 등록으로 꺼지지 않아요. 그 폴더의 server_control.ps1 -Action Stop 으로 먼저 끄세요."
} else {
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
    try {
        Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger `
            -Settings $settings -Principal $principal -Force -ErrorAction Stop | Out-Null
    } catch {
        Fail-Register $_
    }
    Write-Host "작업 '$taskName' 을 등록했습니다. $user 계정으로 로그온하면 서버가 시작됩니다."
    Write-Host "다른 폴더(옮기기 전 옛 폴더)에서 이미 돌고 있던 서버는 이 등록으로 꺼지지 않아요. 그 폴더의 server_control.ps1 -Action Stop 으로 먼저 끄세요."
    Write-Host "재부팅 뒤 로그온 없이도 켜지게 하려면 -AtStartup 을 붙여 다시 실행하세요."
}

# 자동 시작은 작업 스케줄러 한 곳으로 (2026-12-14). 시작 폴더에도 솔박스를 켜는 바로가기가 있으면 두 번 띄우려 한다
# (run_server.ps1 이 두 번째를 막지만, 먼저 뜬 쪽이 관리자 권한이면 끌 수 없다). 지우는 것은 사람이 한다: 여기서는 알리기만.
$found = @()
foreach ($folder in @([Environment]::GetFolderPath("Startup"), [Environment]::GetFolderPath("CommonStartup"))) {
    if (-not $folder -or -not (Test-Path $folder)) { continue }
    foreach ($item in (Get-ChildItem -Path $folder -File -ErrorAction SilentlyContinue)) {
        $text = ""
        if ($item.Extension -eq ".lnk") {
            try {
                $lnk = (New-Object -ComObject WScript.Shell).CreateShortcut($item.FullName)
                $text = "$($lnk.TargetPath) $($lnk.Arguments)"
            } catch { }
        } elseif ($item.Extension -in @(".bat", ".cmd", ".ps1", ".vbs")) {
            $text = Get-Content -Path $item.FullName -Raw -ErrorAction SilentlyContinue
        }
        if ($text -match 'run_server|solbox|SolutionBox') { $found += $item.FullName }
    }
}
if ($found.Count -gt 0) {
    Write-Host ""
    Write-Host "시작 폴더에 솔박스를 켜는 항목이 있어요. 작업 스케줄러와 겹치니 아래 파일을 직접 지워 주세요 (이 스크립트는 지우지 않아요):" -ForegroundColor Yellow
    foreach ($f in $found) { Write-Host "  $f" -ForegroundColor Yellow }
}
Write-Host "지금 바로 시작하려면: powershell -ExecutionPolicy Bypass -File .\scripts\server_control.ps1 -Action Start"
