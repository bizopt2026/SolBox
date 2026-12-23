# 본부 영업기회 SAP 받기 (2026-12-10): SAP 에서 영업기회 엑셀(ZPSE0001)을 받아 솔박스 받는 폴더에 놓는다.
# 솔박스 서버가 1분마다 그 폴더를 보고 가져오므로 이 스크립트는 서버에 접속하지 않는다 (토큰·주소가 필요 없다).
# 매주 목요일 install_sap_sync.ps1 이 등록한 작업이 부른다. 손으로 돌려도 된다:
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\sap_sync.ps1
# SAP 로그인은 이 PC 에 저장한 계정(관리 > 시스템 "SAP 계정" 또는 scripts\sap_account.ps1 -Save)을 쓰고, 없으면 미리 로그인해 둔 SAP 창을 쓴다.
# 결과 한 줄은 <받는 폴더>\sap-sync-status.txt (가져오기 화면에 보인다), 자세한 기록은 sap-sync.log·sap-download.log.
# SAP GUI 스크립팅은 로그온한 바탕화면이 있어야 한다: 서버와 달리 "로그온했을 때만 실행" 작업으로 돌린다.
# 주의: Linux에서 작성되어 실행 검증이 되지 않았습니다. 처음에는 손으로 한 번 돌려 확인하세요.
param(
    # 받는 폴더. config.toml 의 dept_inbox_dir 와 같아야 한다 (생략하면 <저장소>\data\dept_inbox = 설정을 비웠을 때의 기본값)
    [string]$InboxDir = "",
    # SAP 접속 설정 (UTF-16). 생략하면 <저장소>\sap-config.ini (config.toml 옆, 저장소에 올리지 않는다)
    [string]$ConfigPath = ""
)
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
if (-not $InboxDir) { $InboxDir = Join-Path $repo "data\dept_inbox" }
if (-not $ConfigPath) { $ConfigPath = Join-Path $repo "sap-config.ini" }
# 상대 경로는 지금 PowerShell 이 있는 폴더 기준으로 푼다 (.NET 은 다른 기준을 쓴다)
$InboxDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($InboxDir)
$ConfigPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($ConfigPath)
New-Item -ItemType Directory -Force -Path $InboxDir | Out-Null
$logPath = Join-Path $InboxDir "sap-sync.log"
$statusPath = Join-Path $InboxDir "sap-sync-status.txt"
$accountPath = Join-Path $InboxDir "sap-sync-account.txt"   # 어느 PC·Windows 계정으로 돌았는지: 관리 화면이 저장한 계정과 견준다
$utf8 = New-Object System.Text.UTF8Encoding($true)

function Log($m) { [System.IO.File]::AppendAllText($logPath, "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] $m`r`n", $utf8) }
function Status($ok, $m) {
    $kind = if ($ok) { "OK" } else { "FAIL" }
    $one = ($m -replace "[\r\n|]+", " ").Trim()
    [System.IO.File]::WriteAllText($statusPath, "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')|$kind|$one", $utf8)
}

try {
    Log "=== SAP 받기 시작 ==="
    # 저장한 SAP 계정(Windows 자격 증명 관리자, 관리 화면이나 sap_account.ps1 로 저장)은 표준 입력으로만 준다: 명령줄·로그·파일에 남지 않게.
    . (Join-Path $PSScriptRoot "sap_credential.ps1")
    $saved = $null
    try { $saved = [SolBox.SapCred]::WrittenAt($SapCredTarget) } catch { Log "저장된 SAP 계정을 읽지 못함: $($_.Exception.Message)" }
    # 저장한 값은 저장한 Windows 계정만 읽는다. 어느 계정으로 돌았는지 남겨, 못 찾은 까닭을 기록과 화면에서 알 수 있게 한다 (SAP 아이디·비밀번호는 적지 않는다).
    $who = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    Log "$env:COMPUTERNAME PC 의 Windows 계정 $who 로 실행"
    Log $(if ($saved) { "저장된 SAP 계정 사용 ($($saved.ToString('yyyy-MM-dd')) 에 바꿈)" } else { "이 Windows 계정에 저장된 SAP 계정 없음: 로그인된 SAP 창 또는 설정 파일을 쓴다" })
    try { [System.IO.File]::WriteAllText($accountPath, "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')|$env:COMPUTERNAME|$who|$(if ($saved) { 1 } else { 0 })", $utf8) }
    catch { Log "실행 계정 파일을 쓰지 못함: $($_.Exception.Message)" }
    $code = 0
    $out = [SolBox.SapCred]::RunSapDownload([bool]$saved, $ConfigPath, $InboxDir, [ref]$code)
    $lines = @($out -split "\r?\n" | Where-Object { $_ })
    $fail = $lines | Where-Object { $_ -match '^FAIL\|' } | Select-Object -Last 1
    $ok = $lines | Where-Object { $_ -match '^OK\|' } | Select-Object -Last 1
    if ($fail) {
        $why = $fail -replace '^FAIL\|', ''
        $noAccount = $why -match '^SAP login screen is open but no SAP account is saved'
        if ($noAccount -or ($why -match '^login failed' -and -not $saved)) {
            $head = if ($noAccount) { "SAP 로그인 화면에서 멈췄어요" } else { $why }
            $why = "$head - SAP 받기 작업이 도는 Windows 계정($who)에 저장된 SAP 계정이 없어요. 다른 Windows 계정으로 저장한 값은 읽을 수 없어요. " +
                "$env:COMPUTERNAME PC 에 그 계정으로 로그온해 솔박스 폴더에서 .\scripts\sap_account.ps1 -Save 를 실행해 주세요"
        } elseif ($why -match '^login failed') {
            $why += " - SAP 비밀번호가 바뀌었으면 Windows 계정 $who 에 저장한 값을 다시 저장해 주세요 (관리 > 시스템의 SAP 계정, 또는 .\scripts\sap_account.ps1 -Save)"
        }
        throw $why
    }
    if (-not $ok) { throw "SAP 받기 스크립트가 결과를 알리지 않았어요 (종료 코드 $code): $($lines -join ' / ')" }
    $parts = $ok -split '\|'
    $name = Split-Path -Leaf $parts[1]
    Log "받기 성공: $name ($($parts[2])줄)"
    Status $true "$name ($($parts[2])줄) - 솔박스가 1분 안에 가져와요"
    Write-Output $ok
} catch {
    $msg = $_.Exception.Message
    Log "실패: $msg"
    Status $false $msg
    Write-Output "FAIL|$msg"
    exit 1
}
