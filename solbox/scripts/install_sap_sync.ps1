# 본부 영업기회 SAP 받기 작업(scripts\sap_sync.ps1)을 작업 스케줄러에 등록한다 (기본: 매주 목요일 14:30).
# 영업기회 파이프라인 앱이 있는 PC 면 그 앱의 "SalesPipeline-SapSync" 작업(목요일 14:05)이 받은 엑셀을 복사해 쓰고, SAP 에 로그인하지 않는다.
# 그 앱이 없는 PC 에서만 SAP 에서 직접 받는다. SAP GUI 스크립팅은 로그온한 바탕화면이 있어야 하므로 "로그온했을 때만 실행" 으로 등록한다: 그 시각에 이 계정이 로그온해 있어야 하고,
# 놓쳤으면 로그온한 뒤 곧 돈다(-StartWhenAvailable). SAP GUI 가 설치되고 스크립팅이 켜진 PC·계정에서 실행한다.
# 솔박스 서버와 다른 PC 라면 -InboxDir 에 서버가 보는 공유 폴더(config.toml 의 dept_inbox_dir)를 준다.
# 그 앱의 폴더가 기본 자리(C:\Apps\Sales_Pipeline)가 아니면 -PipelineDir 에 그 앱의 data\sap 폴더를 준다.
# 다시 실행하면 고쳐 등록한다. 지우기: -Remove. 지금 한 번 돌리기: -RunNow
# 주의: Linux에서 작성되어 실행 검증이 되지 않았습니다. 처음 실행할 때 내용을 확인하세요.
param(
    [switch]$Remove,
    [switch]$RunNow,
    [ValidateSet("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")][string]$Day = "Thursday",
    [ValidatePattern('^\d{1,2}:\d{2}$')][string]$At = "14:30",
    [string]$InboxDir = "",
    [string]$ConfigPath = "",
    [string]$PipelineDir = "",
    [ValidatePattern('^[A-Za-z0-9_-]+$')][string]$TaskName = "SolutionBox-SapSync"
)
$ErrorActionPreference = "Stop"

if ($Remove) {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction Stop
        Write-Host "작업 '$TaskName' 을 삭제했습니다."
    } else {
        Write-Host "작업 '$TaskName' 이 등록되어 있지 않습니다. 할 일이 없습니다."
    }
    return
}

$repo = Split-Path -Parent $PSScriptRoot
$script = Join-Path $PSScriptRoot "sap_sync.ps1"
if (-not (Test-Path $script)) { throw "sap_sync.ps1 을 찾을 수 없습니다: $script" }
$cfg = if ($ConfigPath) { $ConfigPath } else { Join-Path $repo "sap-config.ini" }
$shared = Test-Path $(if ($PipelineDir) { $PipelineDir } else { "C:\Apps\Sales_Pipeline" })   # 파이프라인 엑셀을 같이 쓰면 SAP 접속 설정이 없어도 된다
if (-not $shared -and -not (Test-Path $cfg)) {
    Write-Host "SAP 접속 설정 파일이 없습니다: $cfg" -ForegroundColor Yellow
    Write-Host "scripts\sap-config.sample.ini 를 그 위치로 복사해 CONN 만 채우고 USERID·PASSWD 는 비워 두세요 (메모장에서 인코딩 'UTF-16 LE' 그대로 저장)." -ForegroundColor Yellow
    Write-Host "SAP 아이디와 비밀번호는 솔박스 관리 > 시스템의 'SAP 계정' 에 저장하세요. 솔박스 서버가 아닌 PC 면 .\scripts\sap_account.ps1 -Save 로 저장하세요." -ForegroundColor Yellow
    Write-Host "영업기회 파이프라인 앱의 tools\sap-config.ini 를 복사해도 됩니다. 그 파일에 비밀번호가 적혀 있으면 PASSWD= 뒤를 지우세요." -ForegroundColor Yellow
    exit 1
}

$arg = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`""
if ($InboxDir) { $arg += " -InboxDir `"$InboxDir`"" }
if ($ConfigPath) { $arg += " -ConfigPath `"$ConfigPath`"" }
if ($PipelineDir) { $arg += " -PipelineDir `"$PipelineDir`"" }
$user = "$env:USERDOMAIN\$env:USERNAME"
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arg -WorkingDirectory $repo
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $Day -At $At
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 20) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
try {
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
        -Description "매주 SAP 영업기회(ZPSE0001)를 받아 솔박스 받는 폴더에 놓는다 (솔박스가 가져온다)" -Force -ErrorAction Stop | Out-Null
} catch {
    Write-Host "작업을 등록하지 못했습니다: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
Write-Host "작업 '$TaskName' 을 등록했습니다: 매주 $Day $At, $user 계정이 로그온해 있을 때."
Write-Host $(if ($shared) { "영업기회 파이프라인이 받은 엑셀을 같이 씁니다 (SAP 에 로그인하지 않음)." } else { "영업기회 파이프라인 폴더가 없어 SAP 에서 직접 받습니다." })
if ($RunNow) {
    Start-ScheduledTask -TaskName $TaskName -ErrorAction Stop
    Write-Host "지금 한 번 시작했습니다. 결과는 솔박스 › 본부 영업기회 › 가져오기 화면의 '자동 가져오기' 에 보입니다."
}
