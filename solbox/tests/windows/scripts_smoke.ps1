# Windows CI 용: solbox\scripts\*.ps1 이 Windows PowerShell 5.1 에서 실제로 도는지 본다 (회사 PC 와 같은 셸).
# 주의: Linux에서 작성되어 실행 검증이 되지 않았습니다. 처음 실행할 때 내용을 확인하세요.
# 실행: powershell -NoProfile -ExecutionPolicy Bypass -File solbox\tests\windows\scripts_smoke.ps1
$ErrorActionPreference = "Stop"
$solbox = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$scripts = Join-Path $solbox "scripts"
$runServer = Join-Path $scripts "run_server.ps1"
$control = Join-Path $scripts "server_control.ps1"
$failures = 0
function Check([bool]$Ok, [string]$What) {
    if ($Ok) { Write-Host "ok   $What" } else { Write-Host "FAIL $What" -ForegroundColor Red; $script:failures++ }
}

# 1) 모든 스크립트가 문법 오류 없이 읽힌다
foreach ($f in Get-ChildItem -Path $scripts -Filter *.ps1) {
    $tokens = $null; $errors = $null
    [System.Management.Automation.Language.Parser]::ParseFile($f.FullName, [ref]$tokens, [ref]$errors) | Out-Null
    Check ($errors.Count -eq 0) "문법: $($f.Name) $($errors | ForEach-Object { $_.Message })"
}

# 2) 함수만 불러 본다
$cfg = Join-Path $env:TEMP "solbox-smoke-config.toml"
Set-Content -Path $cfg -Value "data_dir = 'x'`r`nport = 18443  # 시험" -Encoding UTF8
$env:SOLBOX_CONFIG = $cfg
$env:SOLBOX_RUN_SERVER_LIB = "1"
. $runServer
$env:SOLBOX_RUN_SERVER_LIB = $null
Check ((Get-ConfiguredPort) -eq 18443) "config.toml 의 port 를 읽는다"
$m = Enter-SingleRun
Check ($null -ne $m) "실행 반복 뮤텍스를 잡는다"
$other = Start-Job -ScriptBlock {
    param($path)
    $env:SOLBOX_RUN_SERVER_LIB = "1"
    . $path
    $null -eq (Enter-SingleRun)
} -ArgumentList $runServer
Check ([bool](Receive-Job -Job $other -Wait -AutoRemoveJob)) "다른 프로세스는 같은 뮤텍스를 잡지 못한다"
$m.ReleaseMutex(); $m.Dispose()
Remove-Item Env:\SOLBOX_CONFIG
Set-Location $solbox

# 3) 실제 반복: 가짜 python(오래 기다리는 cmd)으로 띄우고, 두 번째 반복은 막히고, server_control Stop 으로 반복까지 끝난다
$fake = Join-Path $env:TEMP "solbox-fake-python.cmd"
Set-Content -Path $fake -Value "@echo off`r`necho fake server`r`nping -n 120 127.0.0.1 >nul" -Encoding ASCII
$pidFile = Join-Path $solbox "data\run\run_server.pid"
$stopFile = Join-Path $solbox "data\run\stop"
$log = Join-Path $solbox "data\logs\server-console.log"

# 옮길 때 같이 복사된 옛 파일 (2026-12-17). 관리자 러너에서도 돈다 (Status 만 부름).
Check ((Test-NoLogonSession) -is [bool]) "로그온 없는 세션(세션 0)인지 본다"
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $pidFile) | Out-Null
Set-Content -Path $pidFile -Value $PID -Encoding ASCII
$stale = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $control -Action Status 2>&1 | Out-String
Check ($stale -match "실행 반복: 없음") "옛 PID 파일이 상관없는 PowerShell 을 가리키면 이 폴더의 반복으로 보지 않는다"
Check ($stale -match "PID 파일이 이 폴더의 반복을 가리키지 않아요") "Status 가 옛 PID 파일을 알린다"
Set-Content -Path $pidFile -Value @("$PID", "C:\other\solbox") -Encoding UTF8
$stale2 = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $control -Action Status 2>&1 | Out-String
Check ($stale2 -match "실행 반복: 없음") "다른 폴더가 적힌 PID 파일은 이 폴더의 반복으로 보지 않는다"
Remove-Item -Force -Path $pidFile   # 아래 시작 시험이 새 PID 파일을 기다리도록

if ((Test-Elevated) -and (Test-UacOn)) {
    $p = Start-Process -FilePath powershell.exe -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$runServer`" -PythonExe `"$fake`"" -PassThru -Wait -WindowStyle Hidden
    Check ($p.ExitCode -eq 2) "관리자 권한(UAC 켜짐)이면 시작하지 않는다 (종료 코드 $($p.ExitCode))"
    Write-Host "이 러너는 UAC 가 켜진 관리자 권한이라 반복 시험은 건너뜁니다."
} else {
    Write-Host "관리자 권한: $(Test-Elevated), UAC: $(Test-UacOn)"
    Set-Content -Path $stopFile -Value "old" -Encoding ASCII   # 옛 멈춤 신호: 시작할 때 지워져야 한다
    $loop = Start-Process -FilePath powershell.exe -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$runServer`" -PythonExe `"$fake`"" -PassThru -WindowStyle Hidden
    $deadline = (Get-Date).AddSeconds(30)
    while ((Get-Date) -lt $deadline -and -not (Test-Path $pidFile)) { Start-Sleep -Milliseconds 300 }
    Check (Test-Path $pidFile) "반복이 PID 파일을 남긴다"
    Check (-not (Test-Path $stopFile)) "시작할 때 옛 멈춤 신호를 지운다"
    Start-Sleep -Milliseconds 300
    $pidLines = @(Get-Content -Path $pidFile)
    Check ($pidLines.Count -ge 2 -and $pidLines[1] -eq $solbox) "PID 파일 둘째 줄은 이 폴더"
    Start-Sleep -Seconds 2
    $second = Start-Process -FilePath powershell.exe -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$runServer`" -PythonExe `"$fake`"" -PassThru -Wait -WindowStyle Hidden
    Check ($second.ExitCode -eq 3) "두 번째 반복은 뜨지 않는다 (종료 코드 $($second.ExitCode))"
    $stop = Start-Process -FilePath powershell.exe -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$control`" -Action Stop -WaitSeconds 30" -PassThru -Wait -WindowStyle Hidden
    Check ($stop.ExitCode -eq 0) "server_control Stop 이 성공한다 (종료 코드 $($stop.ExitCode))"
    $loop.WaitForExit(30000) | Out-Null
    Check $loop.HasExited "반복이 다시 띄우지 않고 끝났다"
    if ($loop.HasExited) { Check ($loop.ExitCode -eq 0) "반복은 정상으로 끝난다 (종료 코드 $($loop.ExitCode))" } else { Stop-Process -Id $loop.Id -Force }
    Check (-not (Test-Path $pidFile)) "끝날 때 PID 파일을 지운다"
    Check (Test-Path $stopFile) "멈춤 신호가 남아 있다"
    $text = Get-Content -Path $log -Raw -Encoding UTF8
    Check ($text -match "멈춤 신호가 있어") "콘솔 로그에 멈춘 이유가 남는다"
    $status = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $control -Action Status 2>&1 | Out-String
    Check ($status -match "실행 반복: 없음") "Status 가 반복 없음을 보인다"
}

# 4) 로그온 없이 도는 작업 (2026-12-17 회사 PC: -AtStartup 작업이 관리자 권한을 받아 exit 2).
#    S4U(비밀번호 없이 로그온 없이) 작업은 세션 0 에서 돈다: 관리자 러너에서도 반복이 시작하고 server_control Stop 으로 끝나야 한다.
if ((Test-Elevated) -and (Get-Command Register-ScheduledTask -ErrorAction SilentlyContinue)) {
    $tn = "SolBoxSmokeNoLogon"
    Remove-Item -Force -Path $pidFile -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $stopFile) | Out-Null
    Set-Content -Path $stopFile -Value "old" -Encoding ASCII   # 옮길 때 복사된 옛 멈춤 신호
    $taskArg = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$runServer`" -PythonExe `"$fake`""
    $action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $taskArg -WorkingDirectory $solbox
    $principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType S4U -RunLevel Limited
    Register-ScheduledTask -TaskName $tn -Action $action -Principal $principal -Force | Out-Null
    try {
        Start-ScheduledTask -TaskName $tn
        $deadline = (Get-Date).AddSeconds(60)
        while ((Get-Date) -lt $deadline -and -not (Test-Path $pidFile)) { Start-Sleep -Milliseconds 500 }
        Check (Test-Path $pidFile) "로그온 없이 도는 작업은 관리자 권한이어도 반복이 시작한다"
        Check (-not (Test-Path $stopFile)) "시작할 때 옛 멈춤 신호를 지운다"
        Start-Sleep -Milliseconds 500
        $pidLines = @(Get-Content -Path $pidFile -ErrorAction SilentlyContinue)
        Check ($pidLines.Count -ge 2 -and $pidLines[1] -eq $solbox) "PID 파일 둘째 줄은 이 폴더"
        $st = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $control -Action Status -TaskName $tn 2>&1 | Out-String
        Check ($st -match "실행 반복: 돌고 있음") "Status 가 작업이 띄운 반복을 이 폴더의 것으로 본다"
        $stop = Start-Process -FilePath powershell.exe -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$control`" -Action Stop -TaskName $tn -WaitSeconds 30" -PassThru -Wait -WindowStyle Hidden
        Check ($stop.ExitCode -eq 0) "server_control Stop 이 성공한다 (종료 코드 $($stop.ExitCode))"
        $deadline = (Get-Date).AddSeconds(30)
        while ((Get-Date) -lt $deadline -and (Test-Path $pidFile)) { Start-Sleep -Milliseconds 500 }
        Check (-not (Test-Path $pidFile)) "반복이 멈춤 신호를 보고 끝났다"
        $info = Get-ScheduledTaskInfo -TaskName $tn
        Write-Host "작업 마지막 결과: $($info.LastTaskResult)"
        Get-Content -Path $log -Encoding UTF8 -ErrorAction SilentlyContinue | Select-String "로그온 없이|관리자 권한" | Select-Object -Last 3
    } finally {
        Stop-ScheduledTask -TaskName $tn -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $tn -Confirm:$false -ErrorAction SilentlyContinue
    }
}

# 5) SAP 계정 (2026-12-23): Windows 자격 증명 관리자에 저장한 가짜 계정이 표준 입력으로만 VBS 에 닿는다. 실제 SAP 는 부르지 않는다.
. (Join-Path $scripts "sap_credential.ps1")
if ([SolBox.SapCred]::WrittenAt($SapCredTarget)) {
    Write-Host "이 PC 에 저장된 SAP 계정이 있어 SAP 계정 시험은 건너뜁니다."
} else {
    $lab = Join-Path $env:TEMP "solbox sap 시험"   # 빈칸·한글이 든 경로
    $labScripts = Join-Path $lab "scripts"
    Remove-Item -Recurse -Force -Path $lab -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Force -Path $labScripts | Out-Null
    foreach ($n in "sap_sync.ps1", "sap_credential.ps1", "sap_account.ps1") { Copy-Item (Join-Path $scripts $n) $labScripts }
    $labIni = Join-Path $lab "sap-config.ini"
    $utf16 = New-Object System.Text.UnicodeEncoding($false, $true)
    $fakeUser = "TESTUSER01"; $fakePw = "Fake|Pw 한글#9"
    # sap_download.vbs 의 "표준 입력 읽기" 부분만 떼어, 받은 값이 맞는지만 알리는 가짜 VBS 를 만든다
    $vbsText = [System.IO.File]::ReadAllText((Join-Path $scripts "sap_download.vbs"))
    $block = [regex]::Match($vbsText, "(?s)' --- saved account from standard input.*?' --- end of saved account ---").Value
    Check ($block.Length -gt 100) "sap_download.vbs 에서 저장한 계정 읽기 부분을 찾는다"
    $expect = { param($s) (($s.ToCharArray() | ForEach-Object { "ChrW(" + [int]$_ + ")" }) -join " & ") }
    $fakeVbs = "Option Explicit`r`nDim USERID, PASSWD`r`nIf WScript.Arguments(2) = ""stdin"" Then ReadSavedAccount`r`n" +
        "If USERID = """" And PASSWD = """" Then`r`n WScript.Echo ""FAIL|login failed: none given""`r`nElseIf USERID = $(& $expect $fakeUser) And PASSWD = $(& $expect $fakePw) Then`r`n" +
        " WScript.Echo ""OK|C:\x\test.xlsx|3""`r`nElse`r`n WScript.Echo ""FAIL|wrong value""`r`nEnd If`r`n$block`r`n"
    [System.IO.File]::WriteAllText((Join-Path $labScripts "sap_download.vbs"), $fakeVbs, [System.Text.Encoding]::ASCII)
    $sync = Join-Path $labScripts "sap_sync.ps1"
    $account = Join-Path $labScripts "sap_account.ps1"
    $inbox = Join-Path $lab "data\dept_inbox"
    try {
        [System.IO.File]::WriteAllText($labIni, "CONN=x`r`nUSERID=y`r`nPASSWD=old-fake`r`n", $utf16)
        $r = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $sync -PollSeconds 1 2>&1 | Out-String
        $me = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
        $why = [System.IO.File]::ReadAllText((Join-Path $inbox "sap-sync-status.txt"))   # 화면 출력은 코드 페이지에 따라 한글이 깨진다
        Check ($r -match "FAIL\|login failed: none given - " -and $why.Contains("Windows 계정($me)에 저장된 SAP 계정이 없어요")) "저장한 계정이 없으면 빈 줄을 넘기고, 어느 Windows 계정에 없는지와 할 일을 알린다 ($why)"
        Check ([System.IO.File]::ReadAllText((Join-Path $inbox "sap-sync-account.txt")).EndsWith("|$env:COMPUTERNAME|$me|0")) "돈 PC·Windows 계정과 저장 안 됨을 남긴다"
        Check ([System.IO.File]::ReadAllText((Join-Path $inbox "sap-sync.log")).Contains("Windows 계정 $me 로 실행")) "받기 기록에 Windows 계정이 남는다"
        $r = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $account 2>&1 | Out-String
        Check ($r -match "저장 안 됨" -and $r -notmatch "old-fake") "sap_account.ps1 이 저장 안 됨을 보이고 비밀번호는 보이지 않는다"
        [SolBox.SapCred]::Save($SapCredTarget, $fakeUser, (ConvertTo-SecureString $fakePw -AsPlainText -Force))
        $r = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $sync -PollSeconds 1 2>&1 | Out-String
        Check ($r -match "OK\|C:\\x\\test.xlsx\|3") "저장한 아이디·비밀번호가 VBS 에 그대로 닿는다 ($($r.Trim()))"
        Check ([System.IO.File]::ReadAllText((Join-Path $inbox "sap-sync-account.txt")).EndsWith("|$me|1")) "저장한 계정을 썼음을 남긴다"
        Push-Location $lab
        try { $r = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $sync -PollSeconds 1 -InboxDir "rel box" -ConfigPath "sap-config.ini" 2>&1 | Out-String } finally { Pop-Location }
        Check ($r -match "OK\|C:\\x\\test.xlsx\|3" -and (Test-Path (Join-Path $lab "rel box\sap-sync.log"))) "상대 경로로 준 폴더도 지금 폴더 기준으로 쓴다 ($($r.Trim()))"
        # 파이프라인이 받은 엑셀을 같이 쓰면, 저장한 계정이 있어도 SAP 받기(가짜 VBS)를 부르지 않는다
        $pipe = Join-Path $lab "파이프라인 sap"
        New-Item -ItemType Directory -Force -Path $pipe | Out-Null
        $r = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $sync -PollSeconds 1 -WaitMinutes 0 -PipelineDir $pipe 2>&1 | Out-String
        $why = [System.IO.File]::ReadAllText((Join-Path $inbox "sap-sync-status.txt"))
        Check ($r -match "^FAIL\|" -and $r -notmatch "test.xlsx" -and $why.Contains("파이프라인도 오늘 못 받음")) "파이프라인도 못 받았으면 SAP 에 로그인하지 않고 끝낸다 ($why)"
        [System.IO.File]::WriteAllText((Join-Path $pipe "12월5주차_$(Get-Date -Format 'yyyyMMdd').xlsx"), "fake")
        $r = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $sync -PollSeconds 1 -WaitMinutes 0 -PipelineDir $pipe 2>&1 | Out-String
        Check ($r -match "OK\|ZPSE0001_\d{8}_\d{6}\.xlsx" -and @(Get-ChildItem $inbox -Filter "ZPSE0001_*.xlsx").Count -eq 1) "파이프라인이 받은 엑셀을 복사한다 ($($r.Trim()))"
        Check ([System.IO.File]::ReadAllText((Join-Path $inbox "sap-sync-account.txt")).EndsWith("|$me|P")) "파이프라인 엑셀을 같이 썼음을 남긴다"
        $r = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $account 2>&1 | Out-String
        Check ($r -match "저장됨" -and $r -notmatch $fakeUser) "sap_account.ps1 이 저장됨과 바꾼 때만 보인다"
        $traces = (Get-ChildItem -Recurse -File $inbox | ForEach-Object { [System.IO.File]::ReadAllText($_.FullName) }) -join "`n"
        $hex = -join ($fakePw.ToCharArray() | ForEach-Object { ([int]$_).ToString("X4") })
        Check (-not $traces.Contains($fakePw) -and -not $traces.Contains($hex) -and -not $traces.Contains($fakeUser)) "기록·상태 파일에 아이디·비밀번호가 없다"
        # sap_account.ps1 -Save 의 입력 창만 가짜로 바꿔 돌린다: 저장하고 옛 설정 파일의 비밀번호를 비운다
        function Get-Credential { New-Object System.Management.Automation.PSCredential("NEWUSER", (ConvertTo-SecureString "new-fake" -AsPlainText -Force)) }
        . $account -Save
        Check ([System.IO.File]::ReadAllText($labIni) -eq "CONN=x`r`nUSERID=y`r`nPASSWD=`r`n") "저장하면 설정 파일의 비밀번호만 비운다"
        . $account -Remove
        Check ($null -eq [SolBox.SapCred]::WrittenAt($SapCredTarget)) "sap_account.ps1 -Remove 가 지운다"
    } finally {
        [SolBox.SapCred]::Remove($SapCredTarget) | Out-Null
        Remove-Item -Recurse -Force -Path $lab -ErrorAction SilentlyContinue
    }
}

Get-Content -Path $log -Encoding UTF8 -ErrorAction SilentlyContinue | Select-Object -Last 20
if ($failures -gt 0) { Write-Host "$failures 개 실패" -ForegroundColor Red; exit 1 }
Write-Host "모두 통과"
