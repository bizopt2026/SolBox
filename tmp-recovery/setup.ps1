# 복구 스크립트 시험 준비: 새 폴더 솔박스(진짜 서버·인증서·작업), 옛 폴더 흔적(반복 2·작업·시작 폴더·Run·포트 관리자 설정), 베타 반복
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
$crt = ($mc | Where-Object { $_ -like 'ssl_certfile*' }) -replace 'SolBox', 'Solbox'   # 회사 PC 처럼 슬래시·대소문자가 다른 표기
$key = ($mc | Where-Object { $_ -like 'ssl_keyfile*' }) -replace 'SolBox', 'Solbox'
if (-not $crt -or -not $key) { throw "make-cert: $($mc -join ' | ')" }
$cfg = "data_dir = `"data`"`r`nsecret_key = `"ci-secret-0123456789abcdef`"`r`nhost = `"127.0.0.1`"`r`nport = 8443`r`n$crt`r`n$key`r`n"
[System.IO.File]::WriteAllText("$app\config.toml", $cfg, (New-Object System.Text.UTF8Encoding($false)))
Write-Host "config: $crt"
# 새 폴더 작업 (회사 PC 는 로그온 작업이지만 CI 는 로그온이 없어 S4U)
$run = "$app\scripts\run_server.ps1"
$arg = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$run`" -PythonExe `"$app\.venv\Scripts\python.exe`""
$pr = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType S4U -RunLevel Limited
Register-ScheduledTask -TaskName 'SolutionBox' -Action (New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arg -WorkingDirectory $app) -Principal $pr -Force | Out-Null
New-Item -ItemType Directory -Force "$app\data\run" | Out-Null
Set-Content "$app\data\run\stop" 'diagnose-1217' -Encoding UTF8   # 첫 스크립트가 남겼을 수 있는 멈춤 신호
# 옛 폴더: C:\Old\bizopt2026\SolBox 가 C:\Old\bizopt2026.old-1217\SolBox 로 이름이 바뀜
New-Item -ItemType Directory -Force 'C:\Old\bizopt2026.old-1217\SolBox\solbox\scripts' | Out-Null
Copy-Item $run 'C:\Old\bizopt2026.old-1217\SolBox\solbox\scripts\'
$oldRun = 'C:\Old\bizopt2026\SolBox\solbox\scripts\run_server.ps1'
# 옛 반복 2개 (명령줄만 옛 경로: 하나는 따옴표, 하나는 따옴표 없이)
Start-Process powershell.exe -ArgumentList "-NoProfile -WindowStyle Hidden -Command Start-Sleep 1800; # -File `"$oldRun`"" -WindowStyle Hidden
Start-Process powershell.exe -ArgumentList "-NoProfile -WindowStyle Hidden -Command Start-Sleep 1800; # -File $oldRun -PythonExe C:\Old\bizopt2026\SolBox\solbox\.venv\Scripts\python.exe" -WindowStyle Hidden
# 베타: 아직 있는 다른 폴더 → 건드리면 안 됨
New-Item -ItemType Directory -Force 'C:\Beta\solbox\scripts' | Out-Null
Copy-Item $run 'C:\Beta\solbox\scripts\'
$beta = Start-Process powershell.exe -ArgumentList "-NoProfile -WindowStyle Hidden -Command Start-Sleep 1800; # -File `"C:\Beta\solbox\scripts\run_server.ps1`"" -WindowStyle Hidden -PassThru
Set-Content "$env:TEMP\beta.pid" $beta.Id
# 옛 경로 작업 + 상관없는 다른 앱 작업
Register-ScheduledTask -TaskName 'OldSolBox' -Action (New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -File `"$oldRun`"") -Trigger (New-ScheduledTaskTrigger -AtLogOn) -Force | Out-Null
Register-ScheduledTask -TaskName 'OldThings' -Action (New-ScheduledTaskAction -Execute 'powershell.exe' -Argument '-NoProfile -File "C:\Old\bizopt2026\Things\run.ps1"') -Trigger (New-ScheduledTaskTrigger -AtLogOn) -Force | Out-Null
# 시작 폴더·HKCU Run
$su = [Environment]::GetFolderPath('Startup'); New-Item -ItemType Directory -Force $su | Out-Null
Set-Content (Join-Path $su 'oldsolbox.cmd') "powershell -File `"$oldRun`"" -Encoding ASCII
Set-Content (Join-Path $su 'other.cmd') "echo hello" -Encoding ASCII
New-Item -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Force -ErrorAction SilentlyContinue | Out-Null
Set-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'OldSolBox' -Value "powershell -WindowStyle Hidden -File `"$oldRun`""
# 포트 관리자: json(UTF-8, \\ 이스케이프), ini(ANSI·한글 주석, / 표기), vbs(코드: 목록만)
New-Item -ItemType Directory -Force 'C:\Apps\Port_Mgmt\conf' | Out-Null
$json = '{"solbox":{"start":"C:\\Old\\bizopt2026\\SolBox\\solbox\\scripts\\server_control.ps1","cwd":"C:\\Old\\bizopt2026\\SolBox\\solbox"},"things":{"start":"C:\\Old\\bizopt2026\\Things\\run.ps1"}}'
[System.IO.File]::WriteAllText('C:\Apps\Port_Mgmt\conf\apps.json', $json, (New-Object System.Text.UTF8Encoding($false)))
[System.IO.File]::WriteAllText('C:\Apps\Port_Mgmt\settings.ini', "; 포트 관리 설정`r`n[solbox]`r`npath=C:/Old/bizopt2026/SolBox/solbox`r`nport=8443`r`n", [System.Text.Encoding]::GetEncoding(949))   # 회사 PC 의 ANSI(949) 파일 흉내
Set-Content 'C:\Apps\Port_Mgmt\launcher.vbs' "CreateObject(""WScript.Shell"").Run ""powershell -File C:\Old\bizopt2026\SolBox\solbox\scripts\server_control.ps1 -Action Start"", 0" -Encoding ASCII
Start-Sleep 3
Write-Host "준비 끝"
