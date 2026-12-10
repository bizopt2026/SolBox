# 본부 영업기회 SAP 받기 (2026-12-10): SAP 에서 영업기회 엑셀(ZPSE0001)을 받아 솔박스 받는 폴더에 놓는다.
# 솔박스 서버가 1분마다 그 폴더를 보고 가져오므로 이 스크립트는 서버에 접속하지 않는다 (토큰·주소가 필요 없다).
# 매주 목요일 install_sap_sync.ps1 이 등록한 작업이 부른다. 손으로 돌려도 된다:
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\sap_sync.ps1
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
New-Item -ItemType Directory -Force -Path $InboxDir | Out-Null
$logPath = Join-Path $InboxDir "sap-sync.log"
$statusPath = Join-Path $InboxDir "sap-sync-status.txt"
$utf8 = New-Object System.Text.UTF8Encoding($true)

function Log($m) { [System.IO.File]::AppendAllText($logPath, "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] $m`r`n", $utf8) }
function Status($ok, $m) {
    $kind = if ($ok) { "OK" } else { "FAIL" }
    $one = ($m -replace "[\r\n|]+", " ").Trim()
    [System.IO.File]::WriteAllText($statusPath, "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')|$kind|$one", $utf8)
}

try {
    Log "=== SAP 받기 시작 ==="
    $vbs = Join-Path $PSScriptRoot "sap_download.vbs"
    # cmd 로 돌려 cscript 의 표준 오류(VBS 실행 오류)도 함께 받는다 (그냥 부르면 흔적 없이 사라진다)
    $out = & cmd.exe /c "cscript //nologo `"$vbs`" `"$ConfigPath`" `"$InboxDir`" 2>&1"
    $code = $LASTEXITCODE
    $lines = @($out | ForEach-Object { "$_" } | Where-Object { $_ })
    $fail = $lines | Where-Object { $_ -match '^FAIL\|' } | Select-Object -Last 1
    $ok = $lines | Where-Object { $_ -match '^OK\|' } | Select-Object -Last 1
    if ($fail) { throw ($fail -replace '^FAIL\|', '') }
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
