# 자동 시작 점검 스크립트 시험 준비: 새 폴더 솔박스 + 일부러 틀린 작업 설정(꺼짐·트리거 꺼짐·배터리·네트워크·72시간 제한)
$ErrorActionPreference = 'Stop'
$ws = $env:GITHUB_WORKSPACE
$app = 'C:\Apps\SolBox\solbox'
robocopy (Join-Path $ws 'solbox') $app /E /XD .git /NFL /NDL /NJH /NJS | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy $LASTEXITCODE" }
& python -m venv "$app\.venv"
& "$app\.venv\Scripts\python.exe" -m pip install -q -e $app
if ($LASTEXITCODE) { throw "pip $LASTEXITCODE" }
Push-Location $app
$mc = @(& "$app\.venv\Scripts\python.exe" -m app.cli make-cert --host localhost 2>&1 | ForEach-Object { "$_" })
Pop-Location
$crt = ($mc | Where-Object { $_ -like 'ssl_certfile*' }); $key = ($mc | Where-Object { $_ -like 'ssl_keyfile*' })
if (-not $crt -or -not $key) { throw "make-cert: $($mc -join ' | ')" }
$cfg = "data_dir = `"data`"`r`nsecret_key = `"ci-secret-0123456789abcdef`"`r`nhost = `"127.0.0.1`"`r`nport = 8443`r`n$crt`r`n$key`r`n"
[System.IO.File]::WriteAllText("$app\config.toml", $cfg, (New-Object System.Text.UTF8Encoding($false)))
$run = "$app\scripts\run_server.ps1"
$arg = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$run`" -PythonExe `"$app\.venv\Scripts\python.exe`""
$me = "$env:USERDOMAIN\$env:USERNAME"
$pr = New-ScheduledTaskPrincipal -UserId $me -LogonType S4U -RunLevel Limited   # 회사 PC 는 Interactive, CI 는 로그온이 없어 S4U
$tr = New-ScheduledTaskTrigger -AtLogOn -User $me; $tr.Enabled = $false
$st = New-ScheduledTaskSettingsSet -RunOnlyIfNetworkAvailable -MultipleInstances IgnoreNew   # 기본값: 배터리면 시작 안 함·72시간 제한
Register-ScheduledTask -TaskName 'SolutionBox' -Action (New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arg -WorkingDirectory $app) -Trigger $tr -Principal $pr -Settings $st -Force | Out-Null
Disable-ScheduledTask -TaskName 'SolutionBox' | Out-Null
New-Item -ItemType Directory -Force "$app\data\run" | Out-Null
Set-Content "$app\data\run\stop" 'x' -Encoding UTF8
$t = Get-ScheduledTask -TaskName 'SolutionBox'
Write-Host "준비 끝: $($t.State), 배터리 $($t.Settings.DisallowStartIfOnBatteries), 제한 $($t.Settings.ExecutionTimeLimit), 트리거 $($t.Triggers[0].Enabled)"
