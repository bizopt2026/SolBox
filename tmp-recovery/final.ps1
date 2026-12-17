# 문법 검사: Windows PowerShell 5.1 시험 전 (임시 CI 확인 중)
# 솔박스 복구 최종본 (2026-12-17 밤, 개발팀). PowerShell 창에 통째로 붙여 넣고 Enter. 관리자 창이 아니어도 돼요.
# 하는 일 (차례대로, 단계마다 진행 줄을 찍어요)
#  0) 지금 상태: 새 폴더 작업(SolutionBox)·포트 8443
#  1) 옛 폴더(이름을 바꾼 폴더) 경로의 run_server 반복만 끔. 아직 있는 다른 폴더(베타 등)의 반복은 건드리지 않고 목록만
#  2) 옛 경로를 다시 띄울 수 있는 곳: 작업 스케줄러, 시작 폴더(사용자·공용), HKCU/HKLM Run, C:\Apps\Port_Mgmt 설정
#     고치기는 가장 좁게: 작업·시작 폴더·HKCU Run 은 지우지 않고 끄기만, 포트 관리자 설정 파일(json·ini 등)은 .bak-1217 사본을 남기고
#     옛 솔박스 경로 문자열만 새 경로로. 포트 관리자 코드(.vbs·.bat·.ps1)와 HKLM 은 고치지 않고 목록만. 애매하면 목록만.
#  3) 인증서 경로: 솔박스가 직접 읽고, C:\Apps\SolBox 안인지(슬래시·대소문자 무시)와 파일이 있는지만 알려 줌 (값은 내지 않음)
#  4) 새 솔박스가 꺼져 있으면 기존 작업으로 켜고, 포트 8443 이 새 폴더 python 으로 열리는지 확인. 안 뜨면 작업 결과로 원인 판정
#  5) 옛 반복이 바로 다시 뜨는지 20초 지켜봄
# 마지막 두 줄: "되돌리기: ..." (바꾼 것을 되돌리는 명령) 과 "정상 (...)" 또는 "문제 있음: ...".
# 하지 않는 것: app.db·config.toml·sap-config.ini 를 직접 열거나 출력, -ExecutionPolicy Bypass·-AtStartup 사용, 무엇이든 지우기.
& {
$new = 'C:\Apps\SolBox'; $repo = 'C:\Apps\SolBox\solbox'; $port = 8443; $tag = '1217'
$undo = New-Object System.Collections.Generic.List[string]
$issues = New-Object System.Collections.Generic.List[string]
function Norm([string]$s) { if (-not $s) { return '' }; return $s.ToLower().Replace('\\', '\').Replace('/', '\') }
function Ours([string]$s) { return (Norm $s).Contains($new.ToLower()) }
function PortOpen { return [bool](@([System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners() | Where-Object { $_.Port -eq $port }).Count) }
# 명령줄에서 ...\scripts\run_server.ps1 앞의 앱 폴더 (따옴표 안 경로를 먼저, 없으면 띄어쓰기 없는 경로)
function AppDirOf([string]$cmd) {
  if ($cmd -match '"([A-Za-z]:\\[^"]*?)\\scripts\\run_server\.ps1"') { return $Matches[1] }
  if ($cmd -match '([A-Za-z]:\\[^\s"]*?)\\scripts\\run_server\.ps1') { return $Matches[1] }
  return $null
}
function ScriptPathIn([string]$cmd) {
  if ($cmd -match '"([A-Za-z]:\\[^"]+?\.(vbs|ps1|bat|cmd|exe))"') { return $Matches[1] }
  if ($cmd -match '([A-Za-z]:\\[^\s"]+?\.(vbs|ps1|bat|cmd|exe))') { return $Matches[1] }
  return $null
}
function Read-Text([string]$path) {
  $b = [System.IO.File]::ReadAllBytes($path)
  if ($b.Length -ge 3 -and $b[0] -eq 0xEF -and $b[1] -eq 0xBB -and $b[2] -eq 0xBF) { $enc = New-Object System.Text.UTF8Encoding($true) }
  elseif ($b.Length -ge 2 -and $b[0] -eq 0xFF -and $b[1] -eq 0xFE) { $enc = New-Object System.Text.UnicodeEncoding($false, $true) }
  elseif ($b.Length -ge 2 -and $b[0] -eq 0xFE -and $b[1] -eq 0xFF) { $enc = New-Object System.Text.UnicodeEncoding($true, $true) }
  else {
    $enc = New-Object System.Text.UTF8Encoding($false)
    try { [void](New-Object System.Text.UTF8Encoding($false, $true)).GetString($b) } catch { $enc = [System.Text.Encoding]::Default }
  }
  $pre = $enc.GetPreamble().Length
  return @{ Text = $enc.GetString($b, $pre, $b.Length - $pre); Enc = $enc }
}

if (-not (Test-Path (Join-Path $repo 'scripts\run_server.ps1'))) { Write-Host "문제 있음: $repo 에 솔박스가 없어요"; return }

# ---------- 0) 지금 상태 ----------
Write-Host "0) 지금 상태를 봐요..."
$myTask = @(Get-ScheduledTask -ErrorAction SilentlyContinue | Where-Object {
  $a = ($_.Actions | ForEach-Object { "$($_.Arguments) $($_.WorkingDirectory)" }) -join ' '
  ($a -match 'run_server\.ps1') -and (Ours $a)
}) | Select-Object -First 1
if ($myTask) {
  $i0 = Get-ScheduledTaskInfo -TaskName $myTask.TaskName -TaskPath $myTask.TaskPath -ErrorAction SilentlyContinue
  Write-Host ("   작업 '{0}': {1}, 마지막 실행 {2:MM-dd HH:mm:ss}, 결과 {3}" -f $myTask.TaskName, $myTask.State, $i0.LastRunTime, $i0.LastTaskResult)
} else { Write-Host "   새 폴더를 띄우는 작업이 없어요" }
Write-Host ("   포트 {0}: {1}" -f $port, $(if (PortOpen) { '열림' } else { '닫힘' }))

# ---------- 1) 옛 폴더 반복 끄기 ----------
Write-Host "1) 옛 폴더 반복을 찾아 꺼요..."
$all = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue)
$byId = @{}; foreach ($p in $all) { $byId[[int]$p.ProcessId] = $p }
$oldRoots = @{}
# X 가 옛 저장소 뿌리인지: X 는 없고 X.old-1217 (또는 위 폴더가 .old-1217 로 바뀐 자리) 아래에 solbox\scripts\run_server.ps1 이 있을 때만
function Add-OldRoot([string]$x) {
  if (-not $x) { return }
  $x = $x.TrimEnd('\')
  if ((Ours $x) -or (Test-Path (Join-Path $x 'solbox\scripts\run_server.ps1'))) { return }
  $parts = $x.Split('\')
  for ($n = $parts.Count; $n -ge 2; $n--) {
    $head = ($parts[0..($n - 1)] -join '\')
    $rest = if ($n -lt $parts.Count) { ($parts[$n..($parts.Count - 1)] -join '\') } else { '' }
    $moved = $head + '.old-' + $tag
    $probePath = if ($rest) { Join-Path (Join-Path $moved $rest) 'solbox\scripts\run_server.ps1' } else { Join-Path $moved 'solbox\scripts\run_server.ps1' }
    if ((-not (Test-Path $head)) -and (Test-Path $probePath)) { $oldRoots[$x.ToLower()] = $x; return }
  }
}
$sure = @(); $unsure = @()
foreach ($l in @($all | Where-Object { $_.Name -match '^(powershell|pwsh)\.exe$' -and $_.CommandLine -match 'run_server\.ps1' -and -not (Ours $_.CommandLine) })) {
  $app = AppDirOf $l.CommandLine
  if ($app -and (((Norm $app) -match 'bizopt2026') -or -not (Test-Path (Join-Path $app 'scripts\run_server.ps1')))) { $sure += $l; Add-OldRoot (Split-Path -Parent $app) }
  else { $unsure += $l }
}
$stopped = 0; $failed = 0
foreach ($l in $sure) {
  $par = $byId[[int]$l.ParentProcessId]
  $parText = if ($par) { "$($par.Name) PID $($par.ProcessId)" + $(if (ScriptPathIn $par.CommandLine) { " ($(ScriptPathIn $par.CommandLine))" } else { '' }) } else { '이미 끝난 프로그램' }
  Write-Host ("   옛 폴더 반복 PID {0} (시작 {1:HH:mm:ss}, 띄운 프로그램: {2})" -f $l.ProcessId, $l.CreationDate, $parText)
  foreach ($k in @($all | Where-Object { [int]$_.ParentProcessId -eq [int]$l.ProcessId })) {
    foreach ($g in @($all | Where-Object { [int]$_.ParentProcessId -eq [int]$k.ProcessId })) { Stop-Process -Id $g.ProcessId -Force -ErrorAction SilentlyContinue }
    Stop-Process -Id $k.ProcessId -Force -ErrorAction SilentlyContinue
  }
  try { Stop-Process -Id $l.ProcessId -Force -ErrorAction Stop; $stopped++; Write-Host "     → 껐어요" }
  catch { $failed++; Write-Host "     → 끄지 못했어요 (관리자 권한으로 떠 있을 수 있어요)" }
}
foreach ($l in $unsure) { Write-Host "   판단 보류(건드리지 않음): 다른 폴더 반복 PID $($l.ProcessId) — 그 폴더가 아직 있어요 (베타일 수 있어요)" }
if (-not $sure.Count) { Write-Host "   옛 폴더 반복이 없어요" }
if ($failed) { $issues.Add("옛 폴더 반복 $failed 개를 끄지 못했어요 (관리자 PowerShell 에서 다시 붙여 넣기)") }

# ---------- 2) 옛 경로를 다시 띄우는 곳 ----------
Write-Host "2) 옛 경로를 다시 띄우는 곳을 찾아요..."
$pm = 'C:\Apps\Port_Mgmt'
# 2-1) 포트 관리자 폴더의 파일에서 옛 경로 후보를 모은다 (옛 뿌리는 .old-1217 폴더가 실제로 있을 때만 인정)
$rx = '[A-Za-z]:(?:\\\\|\\|/)(?:[^\\/"''\r\n<>|*?]+(?:\\\\|\\|/))*?bizopt2026(?:\\\\|\\|/)?[^"''\r\n<>|*?]*'
$pmFiles = @()
if (Test-Path $pm) {
  $pmFiles = @(Get-ChildItem -Path $pm -Recurse -File -ErrorAction SilentlyContinue | Where-Object { $_.Extension -match '^\.(json|ini|xml|config|cfg|yaml|yml|toml|txt|vbs|bat|cmd|ps1)$' -and $_.Name -notmatch '\.bak-' -and $_.Length -lt 2MB })
} else { Write-Host "   참고: $pm 폴더가 없어요" }
$pmHits = @()
foreach ($f in $pmFiles) {
  $r = Read-Text $f.FullName
  $ms = @([regex]::Matches($r.Text, $rx, 'IgnoreCase') | ForEach-Object { $_.Value })
  if (-not $ms.Count) { continue }
  $pmHits += @{ File = $f; R = $r }
  foreach ($m in $ms) {
    $nm = (Norm $m)
    $x = $nm.Substring(0, $nm.IndexOf('bizopt2026') + 'bizopt2026'.Length)
    Add-OldRoot ($x + '\SolBox'); Add-OldRoot $x
  }
}
Write-Host ("   옛 솔박스 경로: {0}" -f $(if ($oldRoots.Count) { ($oldRoots.Values -join ', ') } else { '확정 못 함 (bizopt2026 와 솔박스가 함께 나오는 경로만 옛 경로로 봐요)' }))
function Old-Ref([string]$s) {
  $t = Norm $s
  if (-not $t) { return $false }
  foreach ($x in $oldRoots.Keys) { if ($t -match ([regex]::Escape($x) + '(\\|"|''|\s|$)')) { return $true } }
  return (($t -match 'bizopt2026(\.old-1217)?\\') -and ($t -match 'solbox|run_server|server_control'))
}
# 2-2) 작업 스케줄러: 옛 경로를 띄우는 작업은 끄기만
foreach ($t in @(Get-ScheduledTask -ErrorAction SilentlyContinue)) {
  $a = ($t.Actions | ForEach-Object { "$($_.Execute) $($_.Arguments) $($_.WorkingDirectory)" }) -join ' '
  if (-not (Old-Ref $a)) { continue }
  Write-Host "   작업 '$($t.TaskPath)$($t.TaskName)' ($($t.State)): 옛 경로를 띄워요"
  if ("$($t.State)" -ne 'Disabled') {
    try { Disable-ScheduledTask -TaskName $t.TaskName -TaskPath $t.TaskPath -ErrorAction Stop | Out-Null; Write-Host "     → 껐어요 (지우지 않음)"; $undo.Add("Enable-ScheduledTask -TaskPath '$($t.TaskPath)' -TaskName '$($t.TaskName)'") }
    catch { $issues.Add("작업 '$($t.TaskName)' 을 끄지 못했어요 (관리자 권한 필요할 수 있어요)") }
  }
}
# 2-3) 시작 폴더 (사용자·공용): 바로가기 대상·인수나 스크립트 자체가 옛 경로면 이름 끝에 .off-1217 을 붙여 끄기. 연결된 스크립트 안에만 있으면 목록만
$sh = New-Object -ComObject WScript.Shell
foreach ($dir in @([Environment]::GetFolderPath('Startup'), [Environment]::GetFolderPath('CommonStartup'))) {
  if (-not $dir -or -not (Test-Path $dir)) { continue }
  foreach ($f in @(Get-ChildItem -Path $dir -File -ErrorAction SilentlyContinue)) {
    $direct = ''; $inner = ''
    if ($f.Extension -eq '.lnk') {
      $lk = $sh.CreateShortcut($f.FullName); $direct = "$($lk.TargetPath) $($lk.Arguments) $($lk.WorkingDirectory)"
      $sp = ScriptPathIn $lk.Arguments; if (-not $sp -and $lk.TargetPath -match '\.(vbs|bat|cmd|ps1)$') { $sp = $lk.TargetPath }
      if ($sp -and (Test-Path $sp)) { $inner = (Read-Text $sp).Text }
    } elseif ($f.Extension -match '^\.(vbs|bat|cmd|ps1)$') { $direct = (Read-Text $f.FullName).Text }
    else { continue }
    if (Old-Ref $direct) {
      $offName = "$($f.Name).off-$tag"
      try { Rename-Item -Path $f.FullName -NewName $offName -ErrorAction Stop; Write-Host "   시작 폴더 '$($f.Name)': 옛 경로를 띄워요 → 이름 끝에 .off-$tag 를 붙여 껐어요"; $undo.Add("Rename-Item -Path '$(Join-Path $dir $offName)' -NewName '$($f.Name)'") }
      catch { $issues.Add("시작 폴더 '$($f.Name)' 을 끄지 못했어요") }
    } elseif (Old-Ref $inner) {
      Write-Host "   시작 폴더 '$($f.Name)': 여는 스크립트 안에 옛 경로가 있어요 (다른 일도 할 수 있어 목록만)"
      $issues.Add("시작 폴더 '$($f.Name)' 이 여는 스크립트에 옛 솔박스 경로")
    }
  }
}
# 2-4) Run 키: HKCU 는 작업 관리자의 '사용 안 함'과 같은 방식으로 끄기, HKLM 은 목록만
$approved = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run'
foreach ($k in @('HKCU:\Software\Microsoft\Windows\CurrentVersion\Run', 'HKCU:\Software\Microsoft\Windows\CurrentVersion\RunOnce', 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Run', 'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run')) {
  $item = Get-ItemProperty -Path $k -ErrorAction SilentlyContinue
  if (-not $item) { continue }
  foreach ($pr in @($item.PSObject.Properties | Where-Object { $_.Name -notin @('PSPath', 'PSParentPath', 'PSChildName', 'PSDrive', 'PSProvider') })) {
    $v = "$($pr.Value)"; $inner = ''
    $sp = ScriptPathIn $v; if ($sp -and $sp -match '\.(vbs|bat|cmd|ps1)$' -and (Test-Path $sp)) { $inner = (Read-Text $sp).Text }
    if (Old-Ref $v) {
      if ($k -eq 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run') {
        try {
          if (-not (Test-Path $approved)) { New-Item -Path $approved -Force | Out-Null }
          $before = (Get-ItemProperty -Path $approved -Name $pr.Name -ErrorAction SilentlyContinue).($pr.Name)
          Set-ItemProperty -Path $approved -Name $pr.Name -Value ([byte[]](3, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)) -Type Binary -ErrorAction Stop
          Write-Host "   Run '$($pr.Name)': 옛 경로를 띄워요 → '사용 안 함'으로 껐어요"
          if ($before) { $undo.Add("Set-ItemProperty -Path '$approved' -Name '$($pr.Name)' -Type Binary -Value ([byte[]]($(@($before) -join ',')))") }
          else { $undo.Add("Remove-ItemProperty -Path '$approved' -Name '$($pr.Name)'") }
        } catch { $issues.Add("Run '$($pr.Name)' 을 끄지 못했어요") }
      } else { Write-Host "   Run '$($pr.Name)' ($k): 옛 경로를 띄워요 (목록만)"; $issues.Add("Run '$($pr.Name)' 이 옛 경로를 띄워요 (고치지 않음)") }
    } elseif (Old-Ref $inner) { Write-Host "   Run '$($pr.Name)': 여는 스크립트 안에 옛 경로 (목록만)"; $issues.Add("Run '$($pr.Name)' 이 여는 스크립트에 옛 솔박스 경로") }
  }
}
# 2-5) 포트 관리자: 설정 파일은 옛 뿌리가 확정됐을 때만 그 문자열을 새 경로로 (.bak-1217 사본 먼저). 코드 파일은 목록만
foreach ($h in $pmHits) {
  $f = $h.File; $text = $h.R.Text; $name = $f.FullName.Substring($pm.Length).TrimStart('\')
  $isCode = $f.Extension -match '^\.(vbs|bat|cmd|ps1)$'
  $changed = $false
  if (-not $isCode) {
    foreach ($x in @($oldRoots.Values)) {
      foreach ($pair in @(@($x.Replace('\', '\\'), $new.Replace('\', '\\')), @($x, $new), @($x.Replace('\', '/'), $new.Replace('\', '/')))) {
        $pat = [regex]::Escape($pair[0]) + '(?=\\|/|"|''|\s|$)'
        $n2 = [regex]::Replace($text, $pat, $pair[1].Replace('$', '$$'), 'IgnoreCase')
        if ($n2 -ne $text) { $text = $n2; $changed = $true }
      }
    }
  }
  $rem = @([regex]::Matches($text, $rx, 'IgnoreCase') | ForEach-Object { $_.Value })
  $solboxLeft = @($rem | Where-Object { (Norm $_) -match 'solbox|run_server|server_control' }).Count
  $otherLeft = $rem.Count - $solboxLeft
  if ($changed) {
    $bak = "$($f.FullName).bak-$tag"
    if (Test-Path $bak) { $bak = "$($f.FullName).bak-$tag-$(Get-Date -Format HHmmss)" }   # 두 번째로 붙여 넣을 때: 첫 사본은 그대로 둔다
    try {
      Copy-Item -Path $f.FullName -Destination $bak -ErrorAction Stop
      [System.IO.File]::WriteAllText($f.FullName, $text, $h.R.Enc)
      Write-Host "   포트 관리자 설정 '$name': 옛 솔박스 경로를 새 경로로 바꿨어요 (사본 $([System.IO.Path]::GetFileName($bak)))"
      $undo.Add("Copy-Item -Path '$bak' -Destination '$($f.FullName)' -Force")
    } catch { $issues.Add("포트 관리자 설정 '$name' 을 고치지 못했어요 ($($_.Exception.Message))") }
  }
  if ($solboxLeft) {
    Write-Host ("   포트 관리자 {0} '{1}': 옛 솔박스 경로 {2} 곳 (그대로 둠, 직접 확인)" -f $(if ($isCode) { '코드' } else { '설정' }), $name, $solboxLeft)
    $issues.Add("포트 관리자 '$name' 에 옛 솔박스 경로 $solboxLeft 곳")
  }
  if ($otherLeft) { Write-Host "   참고: '$name' 에 솔박스가 아닌 옛 폴더 경로 $otherLeft 곳 (다른 앱일 수 있어 그대로 둠)" }
}

# ---------- 3) 인증서 경로 ----------
Write-Host "3) 인증서 경로를 확인해요..."
$pyExe = Join-Path $repo '.venv\Scripts\python.exe'
if ($myTask) { foreach ($s in @($myTask.Actions | ForEach-Object { $_.Arguments })) { if ($s -match '-PythonExe\s+"([^"]+)"') { $pyExe = $Matches[1] } elseif ($s -match '-PythonExe\s+(\S+)') { $pyExe = $Matches[1] } } }
$certNote = ''
if (($pyExe -ne 'python') -and -not (Test-Path $pyExe)) { $certNote = "판정 못 함 (작업이 쓰는 파이썬이 없어요)" }
else {
  $probe = @'
import os, sys
from pathlib import Path
os.chdir(r"C:\Apps\SolBox\solbox"); sys.path.insert(0, r"C:\Apps\SolBox\solbox")
try:
    from app.config import load_settings
    s = load_settings()
except BaseException as e:
    print("CERT readfail " + type(e).__name__); sys.exit(0)
out = []
for k in ("ssl_certfile", "ssl_keyfile"):
    v = getattr(s, k, None)
    if not v:
        out.append(k + ":unset"); continue
    p = Path(str(v)).resolve()
    inside = str(p).lower().replace("/", "\\").startswith("c:\\apps\\solbox\\")
    out.append(k + ":" + ("in" if inside else "out") + "," + ("file" if p.is_file() else "nofile"))
print("CERT " + " ".join(out))
'@
  $pf = Join-Path $env:TEMP "solbox-cert-$tag.py"
  [System.IO.File]::WriteAllText($pf, $probe, (New-Object System.Text.UTF8Encoding($false)))
  $o = @(& $pyExe $pf 2>&1 | ForEach-Object { "$_" })
  Remove-Item -Force $pf -ErrorAction SilentlyContinue
  $c = $o | Where-Object { $_ -like 'CERT *' } | Select-Object -First 1
  if (-not $c) { $certNote = '판정 못 함 (파이썬이 답하지 않았어요)' }
  elseif ($c -like 'CERT readfail*') { $certNote = "판정 못 함 (솔박스가 설정을 읽지 못했어요: $($c.Substring(14)))" }
  else {
    $parts = foreach ($w in $c.Substring(5).Split(' ')) {
      $kv = $w.Split(':'); $nm = if ($kv[0] -eq 'ssl_certfile') { '인증서' } else { '키' }
      switch -Wildcard ($kv[1]) { 'unset' { "$nm 설정 없음(https 아님)" } 'in,file' { "$nm 새 폴더 안·파일 있음" } 'out,file' { "$nm 새 폴더 밖·파일 있음" } 'in,nofile' { "$nm 새 폴더 안·파일 없음" } default { "$nm 새 폴더 밖·파일 없음" } }
    }
    $certNote = ($parts -join ', ')
  }
}
Write-Host "   $certNote"
if ($certNote -match '파일 없음|판정 못 함') { $issues.Add("인증서: $certNote") }

# ---------- 4) 새 솔박스 켜기·판정 ----------
function Owner {
  $c = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
  if (-not $c) { return $null }
  $p = Get-CimInstance Win32_Process -Filter "ProcessId=$($c.OwningProcess)" -ErrorAction SilentlyContinue
  $q = if ($p) { Get-CimInstance Win32_Process -Filter "ProcessId=$($p.ParentProcessId)" -ErrorAction SilentlyContinue } else { $null }
  if ($p -and ((Ours $p.ExecutablePath) -or (Ours $p.CommandLine) -or ($q -and (Ours $q.CommandLine)))) { return [int]$c.OwningProcess }
  return -1
}
function NewLoops { return @(Get-CimInstance Win32_Process -Filter "Name='powershell.exe' OR Name='pwsh.exe'" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -match 'run_server\.ps1' -and (Ours $_.CommandLine) }).Count }
# run_server 가 남긴 자기 안내 줄 가운데 $since 뒤 마지막 것 (python 출력은 내지 않음)
function LastNote($since) {
  $cands = @()
  foreach ($f in @((Join-Path $repo 'data\logs\server-console.log'), (Join-Path $env:TEMP 'solbox-run_server.log'))) {
    if (-not (Test-Path $f)) { continue }
    foreach ($l in @(Get-Content -Path $f -Tail 80 -Encoding UTF8 -ErrorAction SilentlyContinue)) {
      if ($l -match '^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] (.+)$') {
        $t = [datetime]::ParseExact($Matches[1], 'yyyy-MM-dd HH:mm:ss', $null)
        if ($t -ge $since.AddSeconds(-2)) { $cands += New-Object psobject -Property @{ T = $t; M = $Matches[2] } }
      }
    }
  }
  $cands = @($cands | Sort-Object T)
  # 시작을 멈춘 이유·서버 종료 줄을 먼저, 없으면 마지막 줄
  $last = $cands | Where-Object { $_.M -match '시작하지 않았|서버가 끝났|기다립니다|열 수 없|멈춤 신호' } | Select-Object -Last 1
  if (-not $last) { $last = $cands | Select-Object -Last 1 }
  if (-not $last) { return '' }
  $m = $last.M; if ($m.Length -gt 120) { $m = $m.Substring(0, 120) + '…' }; return $m
}
$up = $null
if (PortOpen) { $up = Owner }
if ($up -gt 0) { Write-Host "4) 새 폴더 솔박스가 이미 켜져 있어요 (서버 PID $up)" }
elseif ($up -eq -1) { Write-Host "4) 포트 $port 를 새 폴더가 아닌 프로그램이 잡고 있어요"; $issues.Add("포트 $port 를 새 폴더가 아닌 프로그램이 잡고 있어요 (위의 옛 폴더 반복·포트 관리자 확인)") }
elseif (-not $myTask) { $issues.Add('새 폴더를 띄우는 작업 스케줄러 작업이 없어요') }
else {
  $stopNew = Join-Path $repo 'data\run\stop'
  if (Test-Path $stopNew) { Remove-Item -Force $stopNew -ErrorAction SilentlyContinue; Write-Host "   새 폴더에 남은 멈춤 신호를 지웠어요 (켜려는 것이므로)" }
  $n0 = NewLoops
  if ($n0) { Write-Host "   새 폴더 반복이 이미 $n0 개 돌고 있어요: 작업을 또 켜지 않고 포트가 열리길 기다려요" }
  Write-Host "4) 새 솔박스를 기존 작업 '$($myTask.TaskName)' 으로 켜요 (최대 90초, 10초마다 진행 줄)..."
  $t0 = Get-Date
  if (-not $n0) { Start-ScheduledTask -TaskName $myTask.TaskName -TaskPath $myTask.TaskPath -ErrorAction SilentlyContinue }
  $sawLoop = [bool]$n0
  for ($k = 1; $k -le 90; $k++) {
    Start-Sleep -Seconds 1
    if (PortOpen) { break }
    if ($k % 10 -eq 0) {
      $n = NewLoops; if ($n) { $sawLoop = $true }
      Write-Host "   $k 초: 새 폴더 반복 $n 개, 포트 아직 닫힘"
      if ($k -ge 20 -and -not $n) { break }
    }
  }
  $info = Get-ScheduledTaskInfo -TaskName $myTask.TaskName -TaskPath $myTask.TaskPath -ErrorAction SilentlyContinue
  $ran = [bool]($info -and $info.LastRunTime -ge $t0.AddSeconds(-5))
  $res = if ($info) { [int64]$info.LastTaskResult } else { -999 }
  $note = LastNote $t0
  Write-Host ("   작업 실행됨: {0}, 결과 {1}{2}" -f $(if ($ran -or $n0) { '예' } else { '아니요' }), $res, $(if ($note) { " / run_server 마지막 안내: $note" } else { '' }))
  if (PortOpen) {
    $up = Owner
    if ($up -gt 0) { Write-Host "   포트가 열렸어요. 15초 더 지켜봐요..."; Start-Sleep -Seconds 15; if (-not (Get-Process -Id $up -ErrorAction SilentlyContinue)) { $up = $null; $issues.Add('새 솔박스가 포트를 열었다가 곧 꺼졌어요') } }
    elseif ($up -eq -1) { $issues.Add("포트 $port 를 새 폴더가 아닌 프로그램이 잡았어요") }
  }
  if (-not $up) {
    $why = switch ($res) {
      2 { 'run_server 가 관리자 권한이라 멈췄어요 (종료 코드 2)' }
      3 { '이 폴더 반복이 이미 돈다고 보고 멈췄어요 (종료 코드 3: 이 폴더 잠금을 다른 반복이 잡고 있음, 관리자 권한 반복일 수 있어요)' }
      4 { "포트 $port 를 다른 프로그램이 쓴다고 보고 멈췄어요 (종료 코드 4)" }
      267009 { '반복은 도는데 서버가 90초 안에 포트를 열지 못했어요' }
      default {
        if (-not ($ran -or $n0)) { '작업이 실행되지 않았어요 (작업 설정·로그온 상태 확인 필요)' }
        elseif ($sawLoop) { '반복은 떴는데 서버가 포트를 열지 못했어요' }
        else { "작업이 곧바로 끝났어요 (결과 $res)" }
      }
    }
    $issues.Add("새 솔박스가 안 떴어요: $why" + $(if ($note) { " / run_server 안내: $note" } else { '' }))
  }
}

# ---------- 5) 옛 반복이 다시 뜨는지 ----------
Write-Host "5) 옛 반복이 바로 다시 뜨는지 20초 지켜봐요..."
Start-Sleep -Seconds 20
$again = @(Get-CimInstance Win32_Process -Filter "Name='powershell.exe' OR Name='pwsh.exe'" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -match 'run_server\.ps1' -and -not (Ours $_.CommandLine) -and (((Norm $_.CommandLine) -match 'bizopt2026') -or (-not (Test-Path (Join-Path "$(AppDirOf $_.CommandLine)" 'scripts\run_server.ps1')))) })
if ($again.Count) {
  $who = ($again | ForEach-Object { $pp = Get-CimInstance Win32_Process -Filter "ProcessId=$($_.ParentProcessId)" -ErrorAction SilentlyContinue; if ($pp) { $pp.Name + $(if (ScriptPathIn $pp.CommandLine) { "($(ScriptPathIn $pp.CommandLine))" } else { '' }) } else { '?' } }) -join ', '
  $issues.Add("옛 폴더 반복이 다시 떴어요 ($($again.Count)개, 띄운 프로그램: $who)")
} else { Write-Host "   다시 뜨지 않았어요" }

Write-Host ("되돌리기: " + $(if ($undo.Count) { $undo -join '; ' } else { '바꾼 설정 없음 (끈 옛 반복은 되돌리지 않아요)' }))
if ($issues.Count) { Write-Host ("문제 있음: " + ($issues -join ' / ')) }
else { Write-Host "정상 (옛 반복 $stopped 개 끔, 새 솔박스 서버 PID $up 이 포트 $port 를 열었어요, $certNote)" }
}
