$ErrorActionPreference = 'Continue'
$f = Join-Path $env:GITHUB_WORKSPACE 'tmp-recovery\final.ps1'
$app = 'C:\Apps\SolBox\solbox'
$fail = 0
function Check($ok, $msg) { if ($ok) { Write-Host "OK   $msg" } else { Write-Host "FAIL $msg"; $script:fail++ } }
function RunPaste { $code = Get-Content -Raw -Encoding UTF8 $f; return @(& { Invoke-Expression $code } *>&1 | ForEach-Object { "$_" }) }
$origJson = [System.IO.File]::ReadAllBytes('C:\Apps\Port_Mgmt\conf\apps.json')
$origIni = [System.IO.File]::ReadAllBytes('C:\Apps\Port_Mgmt\settings.ini')
$origVbs = [System.IO.File]::ReadAllBytes('C:\Apps\Port_Mgmt\launcher.vbs')

Write-Host "===== 1차 붙여넣기 ====="
$t = [Diagnostics.Stopwatch]::StartNew(); $out = RunPaste; $t.Stop()
$out | ForEach-Object { Write-Host "| $_" }
Write-Host "걸린 시간: $([int]$t.Elapsed.TotalSeconds) 초"
$last = $out[-1]; $undoLine = $out | Where-Object { $_ -like '되돌리기:*' } | Select-Object -Last 1
Check ($last -like '문제 있음:*' -and $last -match 'launcher\.vbs') "마지막 줄은 문제 있음 + 포트 관리자 코드(launcher.vbs) 목록"
Check ($last -notmatch '새 솔박스가 안 떴어요|인증서|Run ''|작업 ''|시작 폴더') "다른 문제는 없음: $last"
Check (($out -join "`n") -match '인증서 새 폴더 안·파일 있음, 키 새 폴더 안·파일 있음') "인증서 경로 표기(슬래시·대소문자) 오탐 없음"
$olds = @(Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" | Where-Object { $_.CommandLine -match 'bizopt2026' })
Check ($olds.Count -eq 0) "옛 폴더 반복 2개가 꺼짐 (남은 것 $($olds.Count))"
Check ([bool](Get-Process -Id (Get-Content "$env:TEMP\beta.pid") -ErrorAction SilentlyContinue)) "베타(아직 있는 다른 폴더) 반복은 그대로"
Check ((Get-ScheduledTask -TaskName 'OldSolBox').State -eq 'Disabled') "옛 경로 작업은 꺼짐"
Check ((Get-ScheduledTask -TaskName 'OldThings').State -ne 'Disabled') "다른 앱(Things) 작업은 그대로"
$j = [System.IO.File]::ReadAllText('C:\Apps\Port_Mgmt\conf\apps.json')
Check ($j -match [regex]::Escape('C:\\Apps\\SolBox\\solbox\\scripts\\server_control.ps1') -and $j -match [regex]::Escape('"cwd":"C:\\Apps\\SolBox\\solbox"')) "json 의 옛 솔박스 경로가 새 경로로"
Check ($j -match [regex]::Escape('C:\\Old\\bizopt2026\\Things\\run.ps1')) "json 의 다른 앱 경로는 그대로"
Check ((Test-Path 'C:\Apps\Port_Mgmt\conf\apps.json.bak-1217') -and ([Convert]::ToBase64String([System.IO.File]::ReadAllBytes('C:\Apps\Port_Mgmt\conf\apps.json.bak-1217')) -eq [Convert]::ToBase64String($origJson))) "json 사본 .bak-1217 은 원본과 같음"
$ini = [System.IO.File]::ReadAllText('C:\Apps\Port_Mgmt\settings.ini', [System.Text.Encoding]::GetEncoding(949))
Check ($ini -match 'path=C:/Apps/SolBox/solbox' -and $ini -match '포트 관리 설정') "ini(ANSI) 는 / 표기 그대로 새 경로, 한글 주석 유지"
Check ([Convert]::ToBase64String([System.IO.File]::ReadAllBytes('C:\Apps\Port_Mgmt\launcher.vbs')) -eq [Convert]::ToBase64String($origVbs)) "포트 관리자 코드(vbs)는 고치지 않음"
$su = [Environment]::GetFolderPath('Startup')
Check ((Test-Path (Join-Path $su 'oldsolbox.cmd.off-1217')) -and -not (Test-Path (Join-Path $su 'oldsolbox.cmd'))) "시작 폴더 옛 항목은 이름을 바꿔 끔"
Check (Test-Path (Join-Path $su 'other.cmd')) "시작 폴더 다른 항목은 그대로"
$ap = (Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run' -Name 'OldSolBox' -ErrorAction SilentlyContinue).OldSolBox
Check ($ap -and $ap[0] -eq 3) "HKCU Run 옛 항목은 '사용 안 함'"
Check ((Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run').OldSolBox) "HKCU Run 값 자체는 지우지 않음"
$c = Get-NetTCPConnection -LocalPort 8443 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
$p = if ($c) { Get-CimInstance Win32_Process -Filter "ProcessId=$($c.OwningProcess)" } else { $null }
$q = if ($p) { Get-CimInstance Win32_Process -Filter "ProcessId=$($p.ParentProcessId)" } else { $null }
Check ($p -and (($p.ExecutablePath -like 'C:\Apps\SolBox\*') -or ($q -and $q.CommandLine -match 'C:\\Apps\\SolBox'))) "포트 8443 을 새 폴더 python 이 엶 ($($p.ExecutablePath))"
Check (-not (Test-Path "$app\data\run\stop")) "남은 멈춤 신호는 지워짐"
Check ($undoLine -and $undoLine -ne '되돌리기: 바꾼 설정 없음 (끈 옛 반복은 되돌리지 않아요)') "되돌리기 줄이 있음"

Write-Host "===== 되돌리기 줄 실행 ====="
Invoke-Expression $undoLine.Substring('되돌리기: '.Length)
Check ((Get-ScheduledTask -TaskName 'OldSolBox').State -ne 'Disabled') "되돌리기: 작업 다시 켜짐"
Check ([Convert]::ToBase64String([System.IO.File]::ReadAllBytes('C:\Apps\Port_Mgmt\conf\apps.json')) -eq [Convert]::ToBase64String($origJson)) "되돌리기: json 원본"
Check ([Convert]::ToBase64String([System.IO.File]::ReadAllBytes('C:\Apps\Port_Mgmt\settings.ini')) -eq [Convert]::ToBase64String($origIni)) "되돌리기: ini 원본 (바이트까지)"
Check ((Test-Path (Join-Path $su 'oldsolbox.cmd')) -and -not (Test-Path (Join-Path $su 'oldsolbox.cmd.off-1217'))) "되돌리기: 시작 폴더 항목 이름 원래대로"
Check (-not (Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run' -Name 'OldSolBox' -ErrorAction SilentlyContinue)) "되돌리기: Run '사용 안 함' 표시 없앰"

Write-Host "===== 2차 붙여넣기 (vbs 를 치운 뒤, 서버는 켜져 있음) ====="
Move-Item 'C:\Apps\Port_Mgmt\launcher.vbs' "$env:TEMP\launcher.vbs"
$out2 = RunPaste; $out2 | ForEach-Object { Write-Host "| $_" }
Check ($out2[-1] -like '정상 (*') "2차 마지막 줄은 정상: $($out2[-1])"
Check (Test-Path 'C:\Apps\Port_Mgmt\conf\apps.json.bak-1217') "첫 사본은 그대로 남음"

Write-Host "===== 3차: 새 솔박스를 끄고 작업이 막히는 경우 (종료 코드 3 판정) ====="
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$app\scripts\server_control.ps1" -Action Stop -TaskName SolutionBox | Out-Null
Start-Sleep 3
# 이 폴더 잠금을 다른 프로세스가 잡고 있게 한다 (관리자 권한 반복이 남은 상황 흉내)
$sha = [System.Security.Cryptography.SHA256]::Create()
$hash = ($sha.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($app.ToLowerInvariant())) | ForEach-Object { $_.ToString('x2') }) -join ''
$holder = Start-Process powershell.exe -ArgumentList "-NoProfile -Command `$m = New-Object System.Threading.Mutex(`$true, 'Global\SolBox-run_server-$($hash.Substring(0,16))'); Start-Sleep 600" -WindowStyle Hidden -PassThru
Start-Sleep 3
$out3 = RunPaste; $out3 | ForEach-Object { Write-Host "| $_" }
Check ($out3[-1] -like '문제 있음:*' -and $out3[-1] -match '종료 코드 3' -and $out3[-1] -match '시작하지 않았') "3차: 잠금 때문에 안 뜨면 종료 코드 3 으로 판정: $($out3[-1])"
Stop-Process -Id $holder.Id -Force -ErrorAction SilentlyContinue

Write-Host "실패 $fail 개"
exit $fail
