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

Get-Content -Path $log -Encoding UTF8 -ErrorAction SilentlyContinue | Select-Object -Last 20
if ($failures -gt 0) { Write-Host "$failures 개 실패" -ForegroundColor Red; exit 1 }
Write-Host "모두 통과"
