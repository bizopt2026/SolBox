# 솔박스 자동 시작 점검 (2026-12-21, 개발팀). PowerShell 창(관리자 아님)에 통째로 붙여 넣고 Enter.
# 하는 일 (단계마다 진행 줄을 찍어요)
#  0) 관리자 창이면 아무것도 하지 않고 멈춤
#  1) 작업 SolutionBox: 사용 상태, 로그온 트리거(이 사용자·켜짐), 조건(전원·유휴·네트워크), 시간 제한, '이미 실행 중이면', 실행 계정, 동작 경로
#  2) 이번 로그온에 작업이 돌았는지: 부팅·로그온 시각, 마지막 실행 시각·결과, 작업 기록 이벤트, run_server 안내 줄, 남은 stop 파일, 실행 정책
#  3) 지금 포트 8443 서버를 누가 띄웠는지 (작업인지, 직접·다른 프로그램인지)
#  4) 고치기: 작업 설정이 틀렸을 때만. 바꾸기 전에 작업 XML 을 C:\Apps\SolBox\SolutionBox-task.xml.bak-1221 로 내보냄
#     켜기(작업·로그온 트리거), 로그온 트리거가 없으면 이 사용자로 추가, 전원·유휴·네트워크 조건 끄기, 시간 제한 없앰
#     동작 경로·실행 계정·회사 실행 정책은 고치지 않고 알리기만
#  5) 서버가 꺼져 있으면 기존 작업으로 켜고 포트 8443 이 새 폴더 python 으로 열리는지 확인. 켜져 있으면 그대로 둠
# 마지막 두 줄: "되돌리기: ..." 와 "정상 (...)" 또는 "문제 있음: ...".
# 하지 않는 것: 관리자 권한 실행, app.db·config.toml·sap-config.ini 열기·출력, -ExecutionPolicy Bypass·-AtStartup 새로 쓰기, 지우기.
& {
$new = 'C:\Apps\SolBox'; $repo = 'C:\Apps\SolBox\solbox'; $port = 8443; $tag = '1221'
$me = "$env:USERDOMAIN\$env:USERNAME"
$undo = New-Object System.Collections.Generic.List[string]
$issues = New-Object System.Collections.Generic.List[string]
$fixed = New-Object System.Collections.Generic.List[string]
$finds = New-Object System.Collections.Generic.List[string]
function Norm([string]$s) { if (-not $s) { return '' }; return $s.ToLower().Replace('\\', '\').Replace('/', '\') }
function Ours([string]$s) { return (Norm $s).Contains($new.ToLower()) }
function PortOpen { return [bool](@([System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners() | Where-Object { $_.Port -eq $port }).Count) }
function Hex($n) { if ($null -eq $n) { return '' }; return ('0x{0:X}' -f ([int64]$n -band 0xFFFFFFFFL)) }
function T($d) { if (-not $d -or $d.Year -lt 2000) { return '없음' }; return $d.ToString('MM-dd HH:mm:ss') }

# ---------- 0) 관리자 창이면 멈춤 ----------
$admin = (New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if ($admin) {
  Write-Host "이 창은 '관리자 권한으로 실행' 된 창이에요. 아무것도 바꾸지 않았어요."
  Write-Host "PowerShell 을 보통으로(관리자 아님) 새로 열어 다시 붙여 넣어 주세요."
  Write-Host "문제 있음: 관리자 창이라 멈췄어요 (보통 창에서 다시 실행)"
  return
}
if (-not (Test-Path (Join-Path $repo 'scripts\run_server.ps1'))) { Write-Host "문제 있음: $repo 에 솔박스가 없어요"; return }

# ---------- 1) 작업 설정 ----------
Write-Host "1) 작업 SolutionBox 설정을 봐요..."
$task = Get-ScheduledTask -TaskName 'SolutionBox' -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $task) {
  $task = @(Get-ScheduledTask -ErrorAction SilentlyContinue | Where-Object {
    $a = ($_.Actions | ForEach-Object { "$($_.Arguments) $($_.WorkingDirectory)" }) -join ' '
    ($a -match 'run_server\.ps1') -and (Ours $a) }) | Select-Object -First 1
}
if (-not $task) { Write-Host "   작업이 없어요"; Write-Host "되돌리기: 바꾼 것 없음"; Write-Host "문제 있음: 솔박스를 띄우는 작업(SolutionBox)이 없어요. scripts\install_autostart.ps1 로 다시 등록이 필요해요"; return }
$tn = $task.TaskName; $tp = $task.TaskPath
$set = $task.Settings; $pr = $task.Principal
$act = @($task.Actions)[0]
$actText = "$($act.Execute) $($act.Arguments) $($act.WorkingDirectory)"
$logonTrig = @($task.Triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskLogonTrigger' })
function ForMe($t) { $u = Norm $t.UserId; return (-not $u) -or ($u -eq (Norm $me)) -or ($u -eq (Norm $env:USERNAME)) -or ($u.EndsWith('\' + (Norm $env:USERNAME))) }
$myTrig = @($logonTrig | Where-Object { ForMe $_ })
Write-Host ("   상태 {0}, 실행 계정 {1} ({2}, {3}), '이미 실행 중이면' {4}" -f $task.State, $pr.UserId, $pr.LogonType, $pr.RunLevel, $set.MultipleInstances)
Write-Host ("   로그온 트리거 {0} 개 (이 사용자용 {1} 개, 켜진 것 {2} 개), 다른 트리거 {3} 개" -f $logonTrig.Count, $myTrig.Count, @($myTrig | Where-Object { $_.Enabled }).Count, (@($task.Triggers).Count - $logonTrig.Count))
Write-Host ("   조건: 배터리면 시작 안 함 {0}, 배터리로 바뀌면 멈춤 {1}, 유휴일 때만 {2}, 네트워크 있을 때만 {3}, 시간 제한 {4}" -f $set.DisallowStartIfOnBatteries, $set.StopIfGoingOnBatteries, $set.RunOnlyIfIdle, $set.RunOnlyIfNetworkAvailable, $set.ExecutionTimeLimit)
$need = @()
if ($task.State -eq 'Disabled' -or -not $set.Enabled) { $need += '작업 켜기' }
if ($myTrig.Count -eq 0) { $need += '이 사용자 로그온 트리거 추가' }
elseif (@($myTrig | Where-Object { $_.Enabled }).Count -eq 0) { $need += '로그온 트리거 켜기' }
if ($set.DisallowStartIfOnBatteries -or $set.StopIfGoingOnBatteries) { $need += '배터리 조건 끄기' }
if ($set.RunOnlyIfIdle) { $need += '유휴 조건 끄기' }
if ($set.RunOnlyIfNetworkAvailable) { $need += '네트워크 조건 끄기' }
if ($set.ExecutionTimeLimit -and $set.ExecutionTimeLimit -ne 'PT0S') { $need += "시간 제한($($set.ExecutionTimeLimit)) 없애기" }
if (-not (Ours $actText) -or $actText -notmatch 'run_server\.ps1') { $issues.Add("작업 동작이 새 폴더 run_server.ps1 을 띄우지 않아요 (고치지 않았어요)") }
$py = if ($act.Arguments -match '-PythonExe\s+"([^"]+)"') { $Matches[1] } elseif ($act.Arguments -match '-PythonExe\s+(\S+)') { $Matches[1] } else { Join-Path $repo '.venv\Scripts\python.exe' }
if (-not [System.IO.Path]::IsPathRooted($py)) { $py = Join-Path $repo $py }
if (-not (Test-Path $py)) { $issues.Add("작업이 쓰는 python 이 없어요: $py") }
if ($pr.UserId -and -not ((Norm $pr.UserId) -eq (Norm $me) -or (Norm $pr.UserId).EndsWith('\' + (Norm $env:USERNAME)) -or (Norm $pr.UserId) -eq (Norm $env:USERNAME))) { $issues.Add("작업 실행 계정($($pr.UserId))이 지금 사용자($me)와 달라요 (고치지 않았어요)") }
if ($need.Count) { Write-Host ("   고칠 것: " + ($need -join ', ')) } else { Write-Host "   작업 설정은 이상 없어요" }

# ---------- 2) 이번 로그온에 돌았는지 ----------
Write-Host "2) 이번 로그온에 작업이 돌았는지 봐요..."
$info = Get-ScheduledTaskInfo -TaskName $tn -TaskPath $tp -ErrorAction SilentlyContinue
$boot = $null; try { $boot = (Get-CimInstance Win32_OperatingSystem -ErrorAction Stop).LastBootUpTime } catch { }
$sid = [System.Diagnostics.Process]::GetCurrentProcess().SessionId
$logon = (@(Get-Process explorer -ErrorAction SilentlyContinue | Where-Object { $_.SessionId -eq $sid }) | Sort-Object StartTime | Select-Object -First 1).StartTime
Write-Host ("   부팅 {0}, 로그온(탐색기 시작) {1}, 작업 마지막 실행 {2}, 결과 {3} ({4}), 지금 상태 {5}" -f (T $boot), (T $logon), (T $info.LastRunTime), $info.LastTaskResult, (Hex $info.LastTaskResult), $task.State)
$since = if ($logon) { $logon } elseif ($boot) { $boot } else { (Get-Date).AddDays(-1) }
$ranThisLogon = $info -and $info.LastRunTime -and $info.LastRunTime -ge $since.AddMinutes(-1)
# 작업 기록 (이벤트)
$labels = @{ 100='시작'; 101='시작 실패'; 102='끝남'; 103='실행 실패'; 106='등록'; 107='시간 트리거'; 110='사용자가 실행'; 111='작업 스케줄러가 끝냄(시간 제한 등)'; 119='로그온 트리거로 시작'; 129='프로세스 만듦'; 140='작업 바뀜'; 200='동작 시작'; 201='동작 끝남'; 202='동작 실패'; 203='동작 시작 실패'; 322='이미 실행 중이라 새로 띄우지 않음'; 332='로그온되지 않아 실행 안 함' }
$ev = @(); $evNote = ''
try {
  $lg = Get-WinEvent -ListLog 'Microsoft-Windows-TaskScheduler/Operational' -ErrorAction Stop
  if (-not $lg.IsEnabled) { $evNote = '작업 기록이 꺼져 있어 이벤트는 못 봤어요' }
  else {
    $name = ($tp + $tn).Replace("'", '')
    $ev = @(Get-WinEvent -LogName 'Microsoft-Windows-TaskScheduler/Operational' -FilterXPath "*[EventData[Data[@Name='TaskName']='$name']]" -MaxEvents 40 -ErrorAction Stop | Where-Object { $_.TimeCreated -ge (Get-Date).AddDays(-4) })
  }
} catch { if ($_.Exception.Message -notmatch 'No events|일치하는 이벤트|찾을 수 없') { $evNote = "작업 기록을 읽지 못했어요" } }
if ($evNote) { Write-Host "   $evNote" }
$evIds = @()
foreach ($e in @($ev | Sort-Object TimeCreated | Select-Object -Last 15)) {
  $rc = ''; if ($e.Id -eq 201) { try { $x = [xml]$e.ToXml(); $v = @($x.Event.EventData.Data | Where-Object { $_.Name -eq 'ResultCode' })[0].'#text'; if ($v) { $rc = " 결과 $v" } } catch { } }
  $l = if ($labels.ContainsKey($e.Id)) { $labels[$e.Id] } else { "이벤트 $($e.Id)" }
  Write-Host ("   기록 {0} {1}{2}" -f $e.TimeCreated.ToString('MM-dd HH:mm:ss'), $l, $rc)
}
$evAfter = @($ev | Where-Object { $_.TimeCreated -ge $since.AddMinutes(-1) })
foreach ($e in $evAfter) { $evIds += $e.Id }
if (-not $ranThisLogon -and ($evIds -contains 119 -or $evIds -contains 100 -or $evIds -contains 129)) { $ranThisLogon = $true }
# run_server 안내 줄 (로그 파일의 run_server 줄만)
$noteRx = '시작합니다|시작하지 않았|서버가 끝났|기다립니다|멈춤 신호|알림|열 수 없'
$notes = @()
foreach ($lf in @((Join-Path $repo 'data\logs\server-console.log'), (Join-Path $repo 'server-console.log'), (Join-Path $env:TEMP 'solbox-run_server.log'))) {
  if (-not (Test-Path $lf)) { continue }
  try { $tail = @(Get-Content -LiteralPath $lf -Tail 400 -Encoding UTF8 -ErrorAction Stop) } catch { continue }
  foreach ($ln in $tail) {
    if ($ln -match '^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] (.*)$') {
      $ws = $Matches[1]; $wt = $Matches[2]
      if ($wt -notmatch $noteRx) { continue }
      $when = [datetime]::ParseExact($ws, 'yyyy-MM-dd HH:mm:ss', [Globalization.CultureInfo]::InvariantCulture)
      if ($when -ge $since.AddDays(-3)) { $notes += [pscustomobject]@{ When = $when; Text = $wt } }
    }
  }
}
$notes = @($notes | Sort-Object When)
foreach ($n in @($notes | Select-Object -Last 8)) { $tx = $n.Text; if ($tx.Length -gt 150) { $tx = $tx.Substring(0, 150) + '...' }; Write-Host ("   안내 {0} {1}" -f $n.When.ToString('MM-dd HH:mm:ss'), $tx) }
$stopFile = Join-Path $repo 'data\run\stop'
if (Test-Path $stopFile) { Write-Host "   멈춤 신호 파일(data\run\stop)이 남아 있어요 (작업이 시작하면 run_server 가 스스로 지워요)" }
foreach ($sc in @('MachinePolicy', 'UserPolicy')) {
  $pol = "$(Get-ExecutionPolicy -Scope $sc -ErrorAction SilentlyContinue)"
  if ($pol -in @('Restricted', 'AllSigned')) { $issues.Add("회사 실행 정책($sc=$pol)이 run_server.ps1 실행을 막을 수 있어요 (AI도구팀·보안팀 확인, 고치지 않았어요)") }
  elseif ($pol -and $pol -ne 'Undefined') { Write-Host "   실행 정책 $sc = $pol" }
}

# ---------- 3) 지금 서버를 누가 띄웠는지 ----------
Write-Host "3) 지금 포트 $port 서버를 누가 띄웠는지 봐요..."
$all = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue)
$byId = @{}; foreach ($p in $all) { $byId[[int]$p.ProcessId] = $p }
function Owner {
  $c = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
  if (-not $c) { return $null }
  return [int]$c.OwningProcess
}
function Starter([int]$ownerPid) {
  $cur = $byId[$ownerPid]; $hop = 0; $loop = $null
  while ($cur -and $hop -lt 8) {
    if ($cur.Name -match '^(powershell|pwsh)\.exe$' -and $cur.CommandLine -match 'run_server\.ps1') { $loop = $cur; break }
    $cur = $byId[[int]$cur.ParentProcessId]; $hop++
  }
  if (-not $loop) { return @{ Kind = 'none'; Text = '반복(run_server) 없이 떠 있어요' } }
  $par = $byId[[int]$loop.ParentProcessId]
  $pn = if ($par) { $par.Name } else { '' }
  if ($pn -match '^(svchost|taskhostw|taskeng)\.exe$') { return @{ Kind = 'task'; Text = "작업 스케줄러가 띄운 반복(PID $($loop.ProcessId))" } }
  if (-not $par) { if ($task.State -eq 'Running') { return @{ Kind = 'task'; Text = "작업이 실행 중인 반복(PID $($loop.ProcessId))" } }; return @{ Kind = 'manual'; Text = "부모가 이미 끝난 반복(PID $($loop.ProcessId), 작업은 실행 중 아님: 직접 켠 것으로 봐요)" } }
  $ps = ''; if ($par.CommandLine -match '([A-Za-z]:\\[^"]+?\.(vbs|ps1|bat|cmd|exe))') { $ps = " $($Matches[1])" }
  return @{ Kind = 'manual'; Text = "직접 또는 다른 프로그램이 띄운 반복(PID $($loop.ProcessId), 부모 $pn$ps)" }
}
$o = Owner
$who = $null
if ($o) {
  $op = $byId[$o]
  $isOurs = $op -and ((Ours $op.ExecutablePath) -or (Ours $op.CommandLine) -or ($byId[[int]$op.ParentProcessId] -and (Ours $byId[[int]$op.ParentProcessId].CommandLine)))
  if (-not $isOurs) { $issues.Add("포트 $port 를 새 솔박스가 아닌 프로그램이 쓰고 있어요 (PID $o, $(if ($op) { $op.Name }))") ; Write-Host "   새 솔박스가 아닌 프로그램(PID $o)이 포트를 쓰고 있어요" }
  else { $who = Starter $o; Write-Host "   서버 PID $o : $($who.Text)" }
} else { Write-Host "   포트 $port 가 닫혀 있어요 (서버 꺼짐)" }

# 원인 판정
$lr = T $info.LastRunTime
if ($logon -and $logon.Date -lt (Get-Date).Date) { $finds.Add("오늘은 새로 로그온하지 않았어요 (마지막 로그온 $(T $logon)). 로그온 자동 시작은 로그온 때만 돌고 잠금 해제·절전 깨기 때는 돌지 않아요") }
if ($ranThisLogon) {
  $r = [int64]$info.LastTaskResult
  switch ($r) {
    2 { $finds.Add("마지막 실행($lr)은 돌았지만 관리자 권한이라 시작하지 않았어요 (종료 코드 2)") }
    3 { $finds.Add("마지막 실행($lr)은 돌았지만 같은 폴더 반복이 이미 있어 시작하지 않았어요 (종료 코드 3: 먼저 다른 것이 띄움)") }
    4 { $finds.Add("마지막 실행($lr)은 돌았지만 포트를 다른 프로그램이 쓰고 있어 시작하지 않았어요 (종료 코드 4)") }
    0 { if ($task.State -ne 'Running') { $finds.Add("마지막 실행($lr)은 돌았지만 반복이 끝났어요 (멈춤 신호를 받았거나 누가 껐어요)") } }
    267009 { }
    267011 { $finds.Add('작업이 한 번도 실행된 적이 없어요') }
    267014 { $finds.Add("마지막 실행($lr)은 누가 작업을 멈춰 끝났어요 (0x41306: 작업 스케줄러에서 끝내기·포트 관리자 끄기 등)") }
    3221225786 { $finds.Add("마지막 실행($lr)은 창이 닫히거나 Ctrl+C 로 끝났어요 (0xC000013A)") }
    1 { $finds.Add("마지막 실행($lr)은 돌았지만 run_server 가 오류로 끝났어요 (결과 1: 실행 정책이나 PowerShell 오류일 수 있어요)") }
    default { $finds.Add("마지막 실행($lr)은 돌았지만 결과가 $r ($(Hex $r)) 이에요") }
  }
  if ($evIds -contains 111) { $finds.Add('작업 스케줄러가 작업을 끝낸 기록이 있어요 (시간 제한 등)') }
} else {
  if ($need.Count) {
    $finds.Add("이번 로그온($(T $since))에 작업이 돌지 않았어요: 작업 설정 때문($($need -join ', '))")
  } elseif ($evIds -contains 322) {
    $finds.Add("이번 로그온에 작업이 '이미 실행 중' 으로 남아 있어 새로 띄우지 않았어요")
  } elseif ($evIds -contains 332) {
    $finds.Add('작업 스케줄러가 로그온되지 않았다고 보고 실행하지 않았어요')
  } else {
    $issues.Add("이번 로그온($(T $since))에 작업이 돌지 않았는데 설정에서는 이유를 못 찾았어요$(if ($evNote) { " ($evNote)" })")
  }
}
$lastEnd = @($notes | Where-Object { $_.Text -match '서버가 끝났|멈춤 신호|시작하지 않았' } | Select-Object -Last 1)
if ($lastEnd.Count) { Write-Host ("   마지막으로 꺼진 기록: {0} {1}" -f $lastEnd[0].When.ToString('MM-dd HH:mm:ss'), $(if ($lastEnd[0].Text.Length -gt 120) { $lastEnd[0].Text.Substring(0, 120) } else { $lastEnd[0].Text })) }
foreach ($f in $finds) { Write-Host "   판정: $f" }

# ---------- 4) 고치기 ----------
if ($need.Count) {
  Write-Host "4) 작업 설정을 고쳐요 (먼저 백업)..."
  $bak = Join-Path $new "SolutionBox-task.xml.bak-$tag"
  if (Test-Path $bak) { $bak = Join-Path $new ("SolutionBox-task.xml.bak-$tag-" + (Get-Date -Format 'HHmmss')) }
  $ok = $false
  try {
    $xml = Export-ScheduledTask -TaskName $tn -TaskPath $tp -ErrorAction Stop
    [System.IO.File]::WriteAllText($bak, $xml, [System.Text.Encoding]::Unicode)
    Write-Host "   백업: $bak"
    $ok = $true
  } catch { $issues.Add("작업 백업을 못 해 고치지 않았어요: $($_.Exception.Message)") }
  if ($ok) {
    try {
      $t2 = Get-ScheduledTask -TaskName $tn -TaskPath $tp -ErrorAction Stop
      foreach ($tr in @($t2.Triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskLogonTrigger' -and (ForMe $_) })) { $tr.Enabled = $true }
      if ($myTrig.Count -eq 0) { $t2.Triggers = @($t2.Triggers) + @(New-ScheduledTaskTrigger -AtLogOn -User $me) }
      $t2.Settings.Enabled = $true
      $t2.Settings.DisallowStartIfOnBatteries = $false
      $t2.Settings.StopIfGoingOnBatteries = $false
      $t2.Settings.RunOnlyIfIdle = $false
      $t2.Settings.RunOnlyIfNetworkAvailable = $false
      if ($t2.Settings.IdleSettings) { $t2.Settings.IdleSettings.StopOnIdleEnd = $false }
      $t2.Settings.ExecutionTimeLimit = 'PT0S'
      Set-ScheduledTask -InputObject $t2 -ErrorAction Stop | Out-Null
      if ((Get-ScheduledTask -TaskName $tn -TaskPath $tp).State -eq 'Disabled') { Enable-ScheduledTask -TaskName $tn -TaskPath $tp -ErrorAction Stop | Out-Null }
      $undo.Add("Register-ScheduledTask -TaskName '$tn' -TaskPath '$tp' -Xml ([System.IO.File]::ReadAllText('$bak')) -Force | Out-Null")
      $chk = Get-ScheduledTask -TaskName $tn -TaskPath $tp
      $still = @()
      if ($chk.State -eq 'Disabled') { $still += '작업 꺼짐' }
      if (-not @($chk.Triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskLogonTrigger' -and $_.Enabled -and (ForMe $_) }).Count) { $still += '로그온 트리거' }
      if ($chk.Settings.DisallowStartIfOnBatteries -or $chk.Settings.StopIfGoingOnBatteries -or $chk.Settings.RunOnlyIfIdle -or $chk.Settings.RunOnlyIfNetworkAvailable) { $still += '조건' }
      if ($chk.Settings.ExecutionTimeLimit -ne 'PT0S') { $still += '시간 제한' }
      if ($still.Count) { $issues.Add("작업을 고쳤는데 아직 남은 것: $($still -join ', ')") } else { foreach ($n in $need) { $fixed.Add($n) }; Write-Host ("   고침: " + ($need -join ', ')) }
      $task = $chk
    } catch {
      $issues.Add("작업 설정을 바꾸지 못했어요 (권한이 없을 수 있어요): $($_.Exception.Message)")
      if (-not $undo.Count) { Remove-Item -LiteralPath $bak -ErrorAction SilentlyContinue }
    }
  }
} else { Write-Host "4) 고칠 작업 설정이 없어요" }

# ---------- 5) 꺼져 있으면 켜기 ----------
$serverNote = ''
if ($o -and $who) {
  Write-Host "5) 서버가 켜져 있어 그대로 둬요"
  $serverNote = "서버 PID $o 는 $($who.Text)"
} elseif (-not $o -and $task.State -ne 'Disabled') {
  Write-Host "5) 서버가 꺼져 있어 기존 작업으로 켜요..."
  $t0 = Get-Date
  try { Start-ScheduledTask -TaskName $tn -TaskPath $tp -ErrorAction Stop } catch { $issues.Add("작업을 시작하지 못했어요: $($_.Exception.Message)") }
  $up = $false
  for ($s = 0; $s -lt 90; $s += 2) {
    if (PortOpen) { $up = $true; break }
    if ($s -gt 0 -and $s % 10 -eq 0) { Write-Host "   기다리는 중... $s 초" }
    Start-Sleep 2
  }
  $info2 = Get-ScheduledTaskInfo -TaskName $tn -TaskPath $tp -ErrorAction SilentlyContinue
  if ($up) {
    Start-Sleep 3
    $all = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue); $byId = @{}; foreach ($p in $all) { $byId[[int]$p.ProcessId] = $p }
    $o2 = Owner; $op2 = if ($o2) { $byId[$o2] } else { $null }
    $par2 = if ($op2) { $byId[[int]$op2.ParentProcessId] } else { $null }
    if ($op2 -and ((Ours $op2.ExecutablePath) -or ($par2 -and (Ours $par2.CommandLine)) -or (Ours $op2.CommandLine))) { $serverNote = "작업으로 켠 새 솔박스 서버 PID $o2 가 포트 $port 를 열었어요" }
    else { $issues.Add("포트 $port 가 열렸지만 새 폴더 솔박스가 아니에요 (PID $o2)") }
  } else {
    $why = switch ([int64]$info2.LastTaskResult) { 2 { '관리자 권한이라 시작 안 함 (종료 코드 2)' } 3 { '같은 폴더 반복이 이미 있음 (종료 코드 3)' } 4 { '포트를 다른 프로그램이 씀 (종료 코드 4)' } 267009 { '반복은 돌지만 서버가 포트를 못 엶' } default { "작업 결과 $($info2.LastTaskResult) ($(Hex $info2.LastTaskResult))" } }
    $nn = @()
    foreach ($lf in @((Join-Path $repo 'data\logs\server-console.log'), (Join-Path $repo 'server-console.log'), (Join-Path $env:TEMP 'solbox-run_server.log'))) {
      if (Test-Path $lf) { foreach ($ln in @(Get-Content -LiteralPath $lf -Tail 100 -Encoding UTF8 -ErrorAction SilentlyContinue)) { if ($ln -match '^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] (.*)$' -and [datetime]::ParseExact($Matches[1], 'yyyy-MM-dd HH:mm:ss', [Globalization.CultureInfo]::InvariantCulture) -ge $t0.AddSeconds(-2)) { $nn += $Matches[2] } } }
    }
    $pick = @($nn | Where-Object { $_ -match '시작하지 않았|서버가 끝났|기다립니다|열 수 없' } | Select-Object -Last 1)
    if (-not $pick.Count) { $pick = @($nn | Select-Object -Last 1) }
    if ($pick.Count) { $why += ". 안내: " + $(if ($pick[0].Length -gt 140) { $pick[0].Substring(0, 140) } else { $pick[0] }) }
    $issues.Add("작업으로 켰지만 90초 안에 포트 $port 가 열리지 않았어요: $why")
  }
} elseif (-not $o) { $issues.Add('작업이 꺼져 있어 서버를 켜지 못했어요') }

# ---------- 마무리 ----------
Write-Host "참고: 로그온 트리거는 로그온(로그인) 때만 돌아요. 잠금 해제·절전에서 깨기 때는 돌지 않아요. 다음 로그온 뒤 이 스크립트를 다시 붙여 넣으면 자동으로 켜졌는지 볼 수 있어요."
if ($undo.Count) { Write-Host ("되돌리기: " + ($undo -join '; ')) } else { Write-Host "되돌리기: 바꾼 설정 없음" }
$cause = ($finds -join ' / ')
if ($issues.Count) { Write-Host ("문제 있음: " + ($issues -join ' / ') + $(if ($cause) { " (판정: $cause)" })) }
else {
  $parts = @()
  if ($fixed.Count) { $parts += "고침: $($fixed -join ', ')" }
  if ($cause) { $parts += "판정: $cause" }
  if ($serverNote) { $parts += $serverNote }
  Write-Host ("정상 (" + ($parts -join '; ') + ")")
}
}
