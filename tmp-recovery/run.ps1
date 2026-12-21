$ErrorActionPreference = 'Continue'
$f = Join-Path $env:GITHUB_WORKSPACE 'tmp-recovery\autostart.ps1'
$app = 'C:\Apps\SolBox\solbox'
$fail = 0
function Check($ok, $msg) { if ($ok) { Write-Host "OK   $msg" } else { Write-Host "FAIL $msg"; $script:fail++ } }
function RunPaste([bool]$asUser) {
  $code = Get-Content -Raw -Encoding UTF8 $f
  if ($asUser) { $code = $code.Replace('IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)', 'IsInRole([Security.Principal.WindowsBuiltInRole]::Guest)') }   # CI 는 관리자라 시험에서만 보통 사용자처럼
  $o = @(& { Invoke-Expression $code } *>&1 | ForEach-Object { "$_" })
  $o | ForEach-Object { Write-Host "| $_" }
  return $o
}
function OwnerPid { $c = Get-NetTCPConnection -LocalPort 8443 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1; if ($c) { [int]$c.OwningProcess } else { 0 } }
function TaskOk { $t = Get-ScheduledTask -TaskName 'SolutionBox'; return ($t.State -ne 'Disabled') -and $t.Triggers[0].Enabled -and -not $t.Settings.DisallowStartIfOnBatteries -and -not $t.Settings.StopIfGoingOnBatteries -and -not $t.Settings.RunOnlyIfNetworkAvailable -and ($t.Settings.ExecutionTimeLimit -eq 'PT0S') }
$bak = 'C:\Apps\SolBox\SolutionBox-task.xml.bak-1221'

Write-Host "===== 0) 관리자 창 ====="
$out = RunPaste $false
Check ($out[-1] -like '문제 있음: 관리자 창*') "관리자 창이면 멈춤: $($out[-1])"
Check ((Get-ScheduledTask -TaskName 'SolutionBox').State -eq 'Disabled' -and -not (Test-Path $bak)) "관리자 창에서는 아무것도 안 바꿈"

Write-Host "===== 1) 틀린 설정 + 서버 꺼짐 ====="
$sw = [Diagnostics.Stopwatch]::StartNew(); $out = RunPaste $true; $sw.Stop(); Write-Host "걸린 시간 $([int]$sw.Elapsed.TotalSeconds) 초"
Check ($out[-1] -like '정상 (*고침:*') "마지막 줄 정상 + 고침: $($out[-1])"
Check ($out[-1] -match '작업 켜기' -and $out[-1] -match '로그온 트리거 켜기' -and $out[-1] -match '배터리' -and $out[-1] -match '네트워크' -and $out[-1] -match '시간 제한') "고친 것 다섯 가지가 다 적힘"
Check ($out[-1] -match '작업으로 켠 새 솔박스 서버') "작업으로 서버를 켬"
Check (TaskOk) "작업 설정이 실제로 고쳐짐"
Check (Test-Path $bak) "백업 XML 이 있음"
$p = OwnerPid; $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$p" -ErrorAction SilentlyContinue
$par = if ($proc) { Get-CimInstance Win32_Process -Filter "ProcessId=$($proc.ParentProcessId)" } else { $null }
Check ($proc -and (($proc.ExecutablePath -like 'C:\Apps\SolBox\*') -or ($par -and $par.CommandLine -match 'C:\\Apps\\SolBox'))) "포트 8443 은 새 폴더 python ($($proc.ExecutablePath))"
Check (-not (Test-Path "$app\data\run\stop")) "남은 멈춤 신호는 run_server 가 지움"
$undoLine = ($out | Where-Object { $_ -like '되돌리기:*' } | Select-Object -Last 1)
Check ($undoLine -match 'Register-ScheduledTask') "되돌리기 줄: $undoLine"
Invoke-Expression ($undoLine.Substring('되돌리기:'.Length))
$t = Get-ScheduledTask -TaskName 'SolutionBox'
Check ((-not $t.Settings.Enabled) -and $t.Settings.ExecutionTimeLimit -eq 'PT72H' -and -not $t.Triggers[0].Enabled -and $t.Settings.RunOnlyIfNetworkAvailable) "되돌리기로 원래 설정이 돌아옴 ($($t.State), $($t.Settings.ExecutionTimeLimit))"

Write-Host "===== 2) 다시 틀린 설정, 서버는 켜져 있음 ====="
$p1 = OwnerPid
$out = RunPaste $true
Check ($out[-1] -like '정상 (*고침:*') "마지막 줄 정상 + 고침: $($out[-1])"
Check ((OwnerPid) -eq $p1 -and $p1 -gt 0) "켜져 있던 서버는 그대로 (PID $p1)"
Check (($out -join "`n") -match '서버가 켜져 있어 그대로') "서버를 건드리지 않았다고 알림"
Check (TaskOk) "작업 설정이 다시 고쳐짐"
Check (-not (($out -join "`n") -match 'ParseExact') -and (($out -join "`n") -match '안내 \d\d-\d\d')) "run_server 안내 줄을 읽음"
Check (@(Get-ChildItem 'C:\Apps\SolBox' -Filter 'SolutionBox-task.xml.bak-1221*').Count -eq 2) "두 번째 백업은 다른 이름으로 (덮어쓰지 않음)"

Write-Host "===== 3) 설정 정상, 서버는 직접 켬 ====="
Stop-ScheduledTask -TaskName 'SolutionBox' -ErrorAction SilentlyContinue
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'C:\\Apps\\SolBox' -and $_.ProcessId -ne $PID } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep 3
Remove-Item "$app\data\run\run_server.pid" -ErrorAction SilentlyContinue
# CI 는 관리자라 run_server 가 종료 코드 2 로 멈춤 → 직접 켠 반복을 흉내: 명령줄에 run_server.ps1 이 있는 powershell 이 새 폴더 python 으로 포트를 엶
$man = Start-Process powershell.exe -ArgumentList "-NoProfile -WindowStyle Hidden -Command & '$app\.venv\Scripts\python.exe' -m http.server 8443 --bind 127.0.0.1; # -File $app\scripts\run_server.ps1" -WorkingDirectory $app -PassThru
for ($i = 0; $i -lt 60 -and -not (OwnerPid); $i++) { Start-Sleep 1 }
$p3 = OwnerPid
Check ($p3 -gt 0) "직접 켠 서버가 뜸 (PID $p3)"
$out = RunPaste $true
Check ($out[-1] -like '정상 (*') "마지막 줄 정상: $($out[-1])"
Check (($out -join "`n") -match '직접 또는 다른 프로그램이 띄운 반복' -and -not (($out -join "`n") -match 'ParseExact')) "직접 켠 서버라고 알아봄, 로그 날짜 읽기 오류 없음"
Check ((OwnerPid) -eq $p3) "직접 켠 서버는 그대로"
Check (($out | Where-Object { $_ -like '되돌리기:*' }) -match '바꾼 설정 없음') "바꾼 것 없음"
Check (-not ($out -join "`n").Contains('secret_key') -and -not ($out -join "`n").Contains('ci-secret')) "설정 값은 출력하지 않음"

Write-Host ""
Write-Host "실패 $fail 개"
if ($fail) { exit 1 }
