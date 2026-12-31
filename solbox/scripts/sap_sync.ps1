# 본부 영업기회 SAP 받기 (2026-12-10): SAP 영업기회 엑셀(ZPSE0001)을 솔박스 받는 폴더에 놓는다.
# 영업기회 파이프라인 앱이 있는 PC 에서는 그 앱이 오늘 받은 엑셀을 복사해 쓴다 (2026-12-31). SAP 에 로그인하지 않는다:
#   같은 엑셀을 두 번 받지 않고, 두 앱이 틀린 비밀번호로 잇달아 로그인해 SAP 계정이 잠기는 일을 막는다.
#   오늘 파일이 아직 없으면 -WaitMinutes 만큼 기다리고, 끝내 없으면 실패로 적고 끝낸다 (직접 받기로 넘어가지 않는다).
# 그 앱이 없는 PC 에서만 SAP 에서 직접 받는다.
# 솔박스 서버가 1분마다 그 폴더를 보고 가져오므로 이 스크립트는 서버에 접속하지 않는다 (토큰·주소가 필요 없다).
# 매주 목요일 install_sap_sync.ps1 이 등록한 작업이 부른다. 손으로 돌려도 된다:
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\sap_sync.ps1
# 직접 받을 때 SAP 로그인은 이 PC 에 저장한 계정(관리 > 시스템 "SAP 계정" 또는 scripts\sap_account.ps1 -Save)을 쓰고, 없으면 미리 로그인해 둔 SAP 창을 쓴다.
# 결과 한 줄은 <받는 폴더>\sap-sync-status.txt (가져오기 화면에 보인다), 자세한 기록은 sap-sync.log·sap-download.log.
# 직접 받을 때 SAP GUI 스크립팅은 로그온한 바탕화면이 있어야 한다: 서버와 달리 "로그온했을 때만 실행" 작업으로 돌린다.
# 주의: Linux에서 작성되어 실행 검증이 되지 않았습니다. 처음에는 손으로 한 번 돌려 확인하세요.
param(
    # 받는 폴더. config.toml 의 dept_inbox_dir 와 같아야 한다 (생략하면 <저장소>\data\dept_inbox = 설정을 비웠을 때의 기본값)
    [string]$InboxDir = "",
    # SAP 접속 설정 (UTF-16). 생략하면 <저장소>\sap-config.ini (config.toml 옆, 저장소에 올리지 않는다)
    [string]$ConfigPath = "",
    # 영업기회 파이프라인 앱이 SAP 엑셀을 받아 두는 폴더 (읽기만 한다). 오늘 받은 가장 새 엑셀을 쓴다
    [string]$PipelineDir = "C:\Apps\Sales_Pipeline\data\sap",
    # 오늘 파일을 기다리는 시간(분). 두 작업이 같은 시각에 시작해도 파이프라인이 받기를 마칠 만큼. 작업 제한 시간(20분)보다 짧아야 한다
    [ValidateRange(0, 17)][double]$WaitMinutes = 10,
    # 폴더를 다시 보는 사이(초). 파일은 이 사이에 크기와 시각이 그대로일 때만 가져온다
    [ValidateRange(1, 60)][int]$PollSeconds = 10
)
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
if (-not $InboxDir) { $InboxDir = Join-Path $repo "data\dept_inbox" }
if (-not $ConfigPath) { $ConfigPath = Join-Path $repo "sap-config.ini" }
# 상대 경로는 지금 PowerShell 이 있는 폴더 기준으로 푼다 (.NET 은 다른 기준을 쓴다)
$InboxDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($InboxDir)
$ConfigPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($ConfigPath)
$pipelineGiven = $PSBoundParameters.ContainsKey("PipelineDir")
if ($pipelineGiven) { $PipelineDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($PipelineDir) }
New-Item -ItemType Directory -Force -Path $InboxDir | Out-Null
$logPath = Join-Path $InboxDir "sap-sync.log"
$statusPath = Join-Path $InboxDir "sap-sync-status.txt"
$takenPath = Join-Path $InboxDir "sap-sync-taken.txt"   # 마지막으로 넣은 파이프라인 엑셀 (시각|PC|파일 이름|SHA256): 같은 파일을 두 번 넣지 않는다
$accountPath = Join-Path $InboxDir "sap-sync-account.txt"   # 어느 PC·Windows 계정으로 돌았는지: 관리 화면이 저장한 계정과 견준다
$utf8 = New-Object System.Text.UTF8Encoding($true)

function Log($m) { [System.IO.File]::AppendAllText($logPath, "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] $m`r`n", $utf8) }
function Status($ok, $m) {
    $kind = if ($ok) { "OK" } else { "FAIL" }
    $one = ($m -replace "[\r\n|]+", " ").Trim()
    [System.IO.File]::WriteAllText($statusPath, "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')|$kind|$one", $utf8)
}

function RunAccount($used) {
    # 어느 PC·Windows 계정으로, 어떻게 돌았는지 남긴다: 1·0 = 직접 받기(저장한 SAP 계정 있음·없음), P = 파이프라인 엑셀을 같이 씀. SAP 아이디·비밀번호는 적지 않는다.
    try { [System.IO.File]::WriteAllText($accountPath, "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')|$pc|$who|$used", $utf8) }
    catch { Log "실행 계정 파일을 쓰지 못함: $($_.Exception.Message)" }
}

# ---- 파이프라인이 받은 엑셀 같이 쓰기 ----

function Cause($err) { $e = $err.Exception; while ($e.InnerException) { $e = $e.InnerException }; $e }

# 폴더가 있는가: yes / none(정말 없음) / unsure(권한이 없거나 드라이브가 안 보임). "모름"을 "없음"으로 여기지 않는다.
function FolderState($path) {
    try {
        $a = [System.IO.File]::GetAttributes($path)
        if ($a -band [System.IO.FileAttributes]::Directory) { return "yes" } else { return "unsure" }
    } catch {
        $e = Cause $_
        if (-not ($e -is [System.IO.FileNotFoundException] -or $e -is [System.IO.DirectoryNotFoundException])) { return "unsure" }
    }
    try { [System.IO.File]::GetAttributes([System.IO.Path]::GetPathRoot($path)) | Out-Null; return "none" } catch { return "unsure" }
}

# 직접 받아도 되는 PC 인가: 기본 자리를 쓰고, 파이프라인 앱의 폴더·예약 작업·지난번에 같이 쓴 기록이 하나도 없을 때만.
function NoPipelineHere {
    if ($pipelineGiven) { return $false }
    $app = Split-Path -Parent (Split-Path -Parent $PipelineDir)   # ...\Sales_Pipeline
    for ($n = 0; $n -lt 3; $n++) {   # 잠깐 안 보이는 것일 수 있어 세 번 본다
        if ($n) { Start-Sleep -Seconds $PollSeconds }
        if ((FolderState $PipelineDir) -ne "none" -or (FolderState $app) -ne "none") { return $false }
    }
    if (Get-Command Get-ScheduledTask -ErrorAction SilentlyContinue) {
        if (Get-ScheduledTask -TaskName "SalesPipeline-SapSync" -ErrorAction SilentlyContinue) { return $false }
    }
    if (Test-Path -LiteralPath $takenPath) {
        if (([System.IO.File]::ReadAllText($takenPath) -split "\|")[1] -eq $pc) { return $false }
    }
    return $true
}

# 오늘 받은(바뀐 날이 오늘인) 가장 새 엑셀. 여럿이면 이름이 오늘 날짜로 끝나는 것(<주차>_<yyyyMMdd>.xlsx)을 먼저 고르고, 없으면 가장 새 것.
function TodayFile($day) {
    $files = @([System.IO.DirectoryInfo]::new($PipelineDir).GetFiles("*.xlsx") | Where-Object {
        $_.Name -notmatch '^(\.|~\$)' -and $_.LastWriteTime.Date -eq $day } | Sort-Object LastWriteTime)
    $dated = @($files | Where-Object { $_.BaseName.EndsWith($day.ToString('yyyyMMdd')) })
    $script:picked = "오늘 엑셀 $($files.Count)개 가운데 " + $(if ($dated.Count) { "이름이 오늘 날짜로 끝나는 가장 새 것" } else { "가장 새 것" })
    if ($dated.Count) { return $dated[-1] }
    if ($files.Count) { return $files[-1] }
}

# 점 이름으로 복사하고 ZPSE0001_<날짜>_<시각>.xlsx 로 이름을 바꾼다 (서버는 점 이름을 건너뛴다). 누가 쓰고 있으면 열리지 않아 예외가 난다. 원본은 읽기만 한다.
function TakeFile($file) {
    $name = "ZPSE0001_$($file.LastWriteTime.ToString('yyyyMMdd_HHmmss')).xlsx"
    $tmp = Join-Path $InboxDir ".$name"
    $dest = Join-Path $InboxDir $name
    $share = [System.IO.FileShare]::Read -bor [System.IO.FileShare]::Delete
    $in = New-Object System.IO.FileStream($file.FullName, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, $share)
    try {
        $sha = [System.Security.Cryptography.SHA256]::Create()
        $hash = ([System.BitConverter]::ToString($sha.ComputeHash($in)) -replace "-", "")
        if (Test-Path -LiteralPath $takenPath) {
            if (([System.IO.File]::ReadAllText($takenPath).Trim() -split "\|")[-1] -eq $hash) { return "" }
        }
        $in.Position = 0
        $out = New-Object System.IO.FileStream($tmp, [System.IO.FileMode]::Create)
        try { $in.CopyTo($out) } finally { $out.Dispose() }
    } finally { $in.Dispose() }
    if (Test-Path -LiteralPath $dest) { Remove-Item -LiteralPath $dest -Force }
    [System.IO.File]::Move($tmp, $dest)
    [System.IO.File]::WriteAllText($takenPath, "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')|$pc|$($file.Name)|$hash", $utf8)
    return $name
}

function UsePipelineFile {
    RunAccount "P"
    $day = (Get-Date).Date
    $deadline = (Get-Date).AddMinutes($WaitMinutes)
    Log "영업기회 파이프라인이 오늘 받은 엑셀을 쓴다: $PipelineDir (최대 $WaitMinutes 분 기다림, SAP 에 로그인하지 않음)"
    $before = ""; $why = ""; $logged = ""
    while ($true) {
        $sig = ""
        try {
            $file = TodayFile $day
            if ($file) {
                $sig = "$($file.Name)|$($file.Length)|$($file.LastWriteTimeUtc.Ticks)"
                $why = "파이프라인이 오늘 엑셀($($file.Name))을 아직 쓰는 중이거나 다른 프로그램이 잡고 있어요"
                if ($file.Length -gt 0 -and $sig -eq $before) {
                    $new = TakeFile $file
                    if ($new) { Log "가져옴: $($file.Name) -> $new ($($file.Length) 바이트, $picked)"; Status $true "$($file.Name) (영업기회 파이프라인이 받은 엑셀) - 솔박스가 1분 안에 가져와요" }
                    else { Log "이미 넣은 파일: $($file.Name) ($picked)"; Status $true "$($file.Name) (영업기회 파이프라인이 받은 엑셀) - 이미 넣은 파일이라 다시 넣지 않았어요" }
                    Write-Output "OK|$(if ($new) { $new } else { "already taken" })"
                    return
                }
            } else { $why = "파이프라인도 오늘 못 받음" }
        } catch {
            $e = Cause $_
            if (-not $sig) { $why = "파이프라인 폴더($PipelineDir)를 읽지 못했어요 ($($e.Message))" }
            elseif ($e -isnot [System.IO.IOException]) { $why = "파이프라인의 오늘 엑셀을 가져오지 못했어요 ($($e.Message))" }
        }
        if ($why -ne $logged) { Log "기다림: $why"; $logged = $why }
        # 때가 지났어도 방금 처음 본(또는 바뀐) 파일은 2분까지 한 번 더 본다
        $late = (Get-Date) -ge $deadline
        if ($late -and (-not $sig -or $sig -eq $before -or (Get-Date) -ge $deadline.AddMinutes(2))) { break }
        $before = $sig
        Start-Sleep -Seconds $PollSeconds
    }
    throw "$why - SAP 에는 로그인하지 않았어요. 파이프라인 앱의 받기 기록(sync.log)을 확인하고, 그 주는 엑셀을 손으로 올려 주세요"
}

try {
    Log "=== SAP 받기 시작 ==="
    $pc = [System.Environment]::MachineName
    $who = [System.Environment]::UserDomainName + "\" + [System.Environment]::UserName
    try { $who = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name } catch { }
    Log "$pc PC 의 Windows 계정 $who 로 실행"
    if (-not (NoPipelineHere)) { UsePipelineFile; return }
    Log "영업기회 파이프라인 앱이 없는 PC: SAP 에서 직접 받는다"
    # 저장한 SAP 계정(Windows 자격 증명 관리자, 관리 화면이나 sap_account.ps1 로 저장)은 표준 입력으로만 준다: 명령줄·로그·파일에 남지 않게.
    . (Join-Path $PSScriptRoot "sap_credential.ps1")
    $saved = $null
    try { $saved = [SolBox.SapCred]::WrittenAt($SapCredTarget) } catch { Log "저장된 SAP 계정을 읽지 못함: $($_.Exception.Message)" }
    # 저장한 값은 저장한 Windows 계정만 읽는다. 어느 계정으로 돌았는지 남겨, 못 찾은 까닭을 기록과 화면에서 알 수 있게 한다.
    Log $(if ($saved) { "저장된 SAP 계정 사용 ($($saved.ToString('yyyy-MM-dd')) 에 바꿈)" } else { "이 Windows 계정에 저장된 SAP 계정 없음: 로그인된 SAP 창 또는 설정 파일을 쓴다" })
    RunAccount $(if ($saved) { 1 } else { 0 })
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
                "$pc PC 에 그 계정으로 로그온해 솔박스 폴더에서 .\scripts\sap_account.ps1 -Save 를 실행해 주세요"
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
