# 솔박스를 85번까지의 버전으로 되돌리기 (비상용). 일반 PowerShell 창(관리자 아님)에 붙여 넣어요. 5분쯤 걸릴 수 있어요.
#  - 화면이 열리지 않을 때만 써요. 화면이 열리면 관리 > 시스템의 '시스템 업데이트' 버튼으로 되돌려요.
#  - 코드만 85번까지로 돌아가고, 그동안 쓴 자료는 그대로 남아요. 되돌린 버전으로 켜기 전에 백업을 하나 더 만들어요.
#  - 여러 번 붙여 넣어도 괜찮아요. 비밀번호나 다른 앱은 읽지도 바꾸지도 않아요.
# 마지막 줄만 보면 돼요: "정상 ..." 또는 "문제 있음: ...".
& {
$ErrorActionPreference = 'Stop'
$repo = 'C:\Apps\SolBox\solbox'
$base = 'd74783e06ae4dfc4e46585e062e2c4ad24ddba53'
$tmp = Join-Path $env:TEMP ('solbox-rollback-' + [Guid]::NewGuid().ToString('N')); $hf = Join-Path $tmp 'helper.py'
$script:bad = ''; $script:good = ''
function Say($m) { Write-Host "  $m" }
function Native([string]$exe, [string[]]$a) {
  $o = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  try { $lines = @(& $exe @a 2>&1 | ForEach-Object { "$_" }); @{ Code = $LASTEXITCODE; Out = $lines } } finally { $ErrorActionPreference = $o }
}
function Repo-Git([string[]]$a) { Native 'git.exe' (@('-C', $repo) + $a) }
function First($r) { "$(@($r.Out)[0])".Trim() }
$me = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if ($me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
  Write-Host '문제 있음: 관리자 창이에요. 일반 PowerShell 창을 새로 열어 다시 붙여 넣어 주세요 (바꾼 것 없음)'; return
}

$helper = @'
import http.client, json, os, ssl, sys
repo, cmd = sys.argv[1], sys.argv[2]
os.chdir(repo)
sys.path.insert(0, repo)
def out(**kw):
    print("R " + json.dumps(kw), flush=True)
    sys.exit(0)
try:
    from app.config import load_settings
    s = load_settings()
    if cmd == "backup":
        from app import backup
        out(ok=True, name=backup.run_backup(s).name)
    host = "127.0.0.1" if s.host in ("", "0.0.0.0", "::") else s.host
    commit = ""
    try:
        if s.ssl_certfile:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname = False
            ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
            ctx.load_verify_locations(cafile=str(s.ssl_certfile))
            c = http.client.HTTPSConnection(host, s.port, timeout=10, context=ctx)
        else:
            c = http.client.HTTPConnection(host, s.port, timeout=10)
        c.request("GET", "/healthz")
        commit = str(json.loads(c.getresponse().read()).get("commit") or "")
    except Exception:
        pass
    out(ok=True, commit=commit)
except Exception as e:
    out(ok=False, why=type(e).__name__)
'@
function Ask([string]$cmd) {
  $r = Native $py @('-I', '-X', 'utf8', $hf, $repo, $cmd)
  $l = @($r.Out | Where-Object { $_ -cmatch '^R ' }) | Select-Object -Last 1
  if ($l) { return ($l.Substring(2) | ConvertFrom-Json) }
  return (New-Object psobject -Property @{ ok = $false; why = "종료 코드 $($r.Code)" })
}
function Control([string]$act) { (Native 'powershell.exe' @('-NoProfile', '-NonInteractive', '-File', $ctl, '-Action', $act, '-WaitSeconds', '300')).Code -eq 0 }
function Task-State { "$((Get-ScheduledTask -TaskName 'SolutionBox').State)" }
function Stop-Box {
  # 멈춤 신호를 먼저 남기고 서버가 하던 일을 마치고 끝나길 기다린 다음, 남은 것이 있으면 server_control.ps1 이 끝낸다.
  $run = Join-Path $repo 'data\run'; New-Item -ItemType Directory -Force -Path $run | Out-Null
  [IO.File]::WriteAllText((Join-Path $run 'stop'), (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
  for ($i = 0; $i -lt 45 -and (Test-Path (Join-Path $run 'run_server.pid')); $i++) { Start-Sleep -Seconds 1 }
  if (-not (Control 'Stop')) { return $false }
  for ($i = 0; $i -lt 20 -and (Task-State) -eq 'Running'; $i++) { Start-Sleep -Seconds 1 }
  return $true
}
function Wait-Base { for ($i = 0; $i -lt 12; $i++) { if ((Ask 'running').commit -eq $base) { return $true }; Start-Sleep -Seconds 5 }; return $false }

function Main {
  if (-not (Test-Path -LiteralPath $ctl)) { return "솔박스가 $repo 에 없어요 (바꾼 것 없음)" }
  $auto = Get-ScheduledTask -TaskName 'SolutionBox' -ErrorAction SilentlyContinue
  $autoArg = @($auto.Actions | ForEach-Object { "$($_.Arguments)" }) -join ' '
  if (-not $auto -or $autoArg -notlike "*$repo\scripts\run_server.ps1*") { return '자동 시작 작업(SolutionBox)이 이 폴더를 가리키지 않아요 (바꾼 것 없음)' }
  if ($autoArg -match '-PythonExe\s+"?([^"]+python\.exe)') { $script:py = $Matches[1] }
  if (-not (Test-Path -LiteralPath $py)) { return "솔박스 파이썬이 없어요 (바꾼 것 없음)" }
  $pol = "$((Native 'powershell.exe' @('-NoProfile', '-NonInteractive', '-Command', 'Get-ExecutionPolicy')).Out | Select-Object -Last 1)".Trim()
  if (@('RemoteSigned', 'Unrestricted', 'Bypass') -notcontains $pol) { return "이 PC 의 실행 정책($pol)에서는 켜고 끄는 스크립트가 돌지 않아요 (바꾼 것 없음)" }
  $branch = First (Repo-Git @('rev-parse', '--abbrev-ref', 'HEAD')); $old = First (Repo-Git @('rev-parse', 'HEAD'))
  if ($old -notmatch '^[0-9a-f]{40}$') { return '솔박스 폴더의 버전을 읽지 못했어요 (바꾼 것 없음)' }
  if ($branch -ne 'main') { return "솔박스 폴더가 main 이 아니라 '$branch' 예요 (바꾼 것 없음)" }
  if ((Repo-Git @('merge-base', '--is-ancestor', $base, $old)).Code -ne 0) { return "이 PC 는 아직 85번까지 올라가지 않아 되돌릴 것이 없어요 (지금 $($old.Substring(0, 7)), 바꾼 것 없음)" }
  $st = Repo-Git @('status', '--porcelain', '--untracked-files=no')
  if ($st.Code -ne 0) { return '솔박스 폴더의 상태를 읽지 못했어요 (바꾼 것 없음)' }
  $dirty = @($st.Out | Where-Object { "$_" -cmatch '^[ MADRCUT]{2} ' })
  if ($dirty.Count) { return "솔박스 폴더에 직접 고친 파일이 $($dirty.Count)개 있어 멈췄어요 (바꾼 것 없음)" }

  New-Item -ItemType Directory -Force -Path $tmp | Out-Null
  [IO.File]::WriteAllText($hf, $helper, (New-Object Text.UTF8Encoding($false)))
  if ($old -eq $base -and (Ask 'running').commit -eq $base) { $script:good = '이미 85번까지의 버전으로 켜져 있어요'; return '' }

  Say '서버를 꺼요'
  if (-not (Stop-Box)) { return '솔박스 서버를 끄지 못했어요 (버전은 그대로예요)' }
  $moved = $old -ne $base
  if ($moved) {
    $needPip = (Repo-Git @('diff', '--quiet', $base, $old, '--', 'pyproject.toml')).Code -ne 0
    Say "85번까지의 버전으로 되돌려요 ($($old.Substring(0, 7)) -> $($base.Substring(0, 7)))"
    if ((Repo-Git @('reset', '--hard', $base)).Code -ne 0 -or (First (Repo-Git @('rev-parse', 'HEAD'))) -ne $base) {
      $on = Control 'Start'
      return '버전을 되돌리지 못했어요' + $(if ($on) { ' (솔박스는 켜져 있어요)' } else { ' (솔박스가 꺼져 있어요)' })
    }
    if ($needPip) {
      Say '필요한 패키지를 맞춰요 (몇 분 걸릴 수 있어요)'
      if ((Native $py @('-m', 'pip', 'install', '-q', '-e', $repo)).Code -ne 0) { Say '패키지를 맞추지 못했지만 이어서 해 봐요' }
    }
  }
  Say '백업을 만들어요'
  $b = Ask 'backup'
  if (-not $b.ok) {
    # 백업 없이 옛 버전으로 자료를 열지 않는다: 버전을 원래대로 돌려놓고 멈춘다.
    if ($moved) { $null = Repo-Git @('reset', '--hard', $old) }
    $on = Control 'Start'
    return "백업을 만들지 못해 원래 버전으로 두었어요 ($($b.why))" + $(if ($on) { '. 솔박스는 켜져 있어요' } else { '. 솔박스가 꺼져 있어요' })
  }
  Say "백업: $($b.name)"
  Say '서버를 켜요'
  $on = Control 'Start'
  if ($on -and (Wait-Base)) { $script:good = "85번까지의 버전으로 켜졌어요, 자료는 그대로, 백업 $($b.name)"; return '' }
  return "85번까지로 되돌렸는데 솔박스가 켜지지 않았어요 (자료는 그대로, 백업 $($b.name))"
}

Write-Host '솔박스를 85번까지의 버전으로 되돌려요' -ForegroundColor Cyan
$ctl = Join-Path $repo 'scripts\server_control.ps1'
$script:py = Join-Path $repo '.venv\Scripts\python.exe'
try { $script:bad = "$(@(Main) | Select-Object -Last 1)" }
catch { $script:bad = "되돌리는 중 오류가 났어요 ($($_.Exception.Message))" }
finally { Remove-Item -LiteralPath $hf, $tmp -Force -ErrorAction SilentlyContinue }
Write-Host ''
if ($script:bad) { Write-Host "문제 있음: $($script:bad). 이 줄을 듀실장에게 보내 주세요" } else { Write-Host "정상 ($($script:good))" }
}
