$ErrorActionPreference = 'Continue'
$ws = $env:GITHUB_WORKSPACE
$base = 'd74783e06ae4dfc4e46585e062e2c4ad24ddba53'
$root = 'C:\Apps\SolBox'; $app = "$root\solbox"; $py = "$app\.venv\Scripts\python.exe"
$fail = 0
function Check($ok, $msg) { if ($ok) { Write-Host "OK   $msg" } else { Write-Host "FAIL $msg" -ForegroundColor Red; $script:fail++ } }
function RunPaste([bool]$asUser) {
  $code = [IO.File]::ReadAllText("$ws\tmp-rollback\rollback.ps1", [Text.Encoding]::UTF8)
  if ($asUser) { $code = $code.Replace('[Security.Principal.WindowsBuiltInRole]::Administrator', '[Security.Principal.WindowsBuiltInRole]::Guest') }   # CI 는 관리자라 시험에서만 보통 사용자처럼
  $sw = [Diagnostics.Stopwatch]::StartNew()
  $o = @(& { Invoke-Expression $code } *>&1 | ForEach-Object { "$_" })
  $o | ForEach-Object { Write-Host "| $_" }; Write-Host "  ($([int]$sw.Elapsed.TotalSeconds)초)"
  return $o
}
function Head { "$(git -C $root rev-parse HEAD)".Trim() }
function Live { try { (Invoke-RestMethod -Uri 'http://127.0.0.1:8443/healthz' -TimeoutSec 10).commit } catch { '' } }
function Ctl([string]$a) { & powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$app\scripts\server_control.ps1" -Action $a | ForEach-Object { Write-Host "  $_" }; $LASTEXITCODE -eq 0 }
function Backups { @(Get-ChildItem "$app\backups" -Directory -ErrorAction SilentlyContinue).Count }
function Sql([string]$code) { [IO.File]::WriteAllText("$env:TEMP\q.py", "import sqlite3`nc=sqlite3.connect(r'$app\data\app.db')`n$code`n"); (& $py "$env:TEMP\q.py") -join '|' }

# ---------- 준비: 85번으로 설치한 뒤 새 버전으로 올린 PC ----------
git config --global user.email ci@example.test; git config --global user.name ci; git config --global core.longpaths true
git clone -q --no-checkout $ws $root
git -C $root checkout -q -B main $base
& python -m venv "$app\.venv"; & $py -m pip install -q -e $app
[IO.File]::WriteAllText("$app\config.toml", "data_dir = `"data`"`r`nsecret_key = `"ci-secret-0123456789abcdef`"`r`nhost = `"127.0.0.1`"`r`nport = 8443`r`nai_worker_enabled = false`r`n", (New-Object Text.UTF8Encoding($false)))
$run = "$app\scripts\run_server.ps1"
$arg = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$run`" -PythonExe `"$py`""
$me = "$env:USERDOMAIN\$env:USERNAME"
Register-ScheduledTask -TaskName 'SolutionBox' -Action (New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arg -WorkingDirectory $app) -Principal (New-ScheduledTaskPrincipal -UserId $me -LogonType S4U -RunLevel Limited) -Settings (New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew) -Force | Out-Null

$m = "$app\app\models.py"; $t = [IO.File]::ReadAllText($m, [Text.Encoding]::UTF8)
$anchor = "    industry: Mapped[str] = mapped_column(String, default=`"`")"
$i = $t.IndexOf($anchor, $t.IndexOf('class Customer('))
if ($i -lt 0) { throw 'anchor' }
$t = $t.Insert($i, "    rb_new: Mapped[str | None] = mapped_column(String, nullable=True)`n")
[IO.File]::WriteAllText($m, $t, (New-Object Text.UTF8Encoding($false)))
$pp = "$app\pyproject.toml"; [IO.File]::WriteAllText($pp, [IO.File]::ReadAllText($pp, [Text.Encoding]::UTF8).Replace('version = "1.0.0"', 'version = "1.1.0"'), (New-Object Text.UTF8Encoding($false)))
git -C $root commit -qam "새 버전 (칸 하나, 버전 올림)"; $new = Head

Write-Host '===== 1) 관리자 창 ====='
$o = @(RunPaste $false)
Check ($o[-1] -like '문제 있음: 관리자 창*' -and (Head) -eq $new) '관리자 창이면 아무것도 안 바꾸고 멈춤'

Write-Host '===== 2) 새 버전이 켜져 있고 자료를 씀 ====='
Check (Ctl 'Start') '새 버전 서버가 켜짐'
Check ((Live) -eq $new) '새 버전으로 돌고 있음'
$null = Sql "c.execute(`"insert into customers(name,industry,contact,memo,aliases,rb_new,created_at,updated_at) values('CI-A','','','','','new-value','2027-01-01 00:00:00','2027-01-01 00:00:00')`"); c.commit()"
Check ((Sql "print(c.execute('select name,rb_new from customers').fetchall())") -match 'new-value') '새 버전에서 자료를 씀'
$b0 = Backups
$o = @(RunPaste $true)
Check ($o[-1] -like '정상 (85번까지*') "마지막 줄: $($o[-1])"
Check ((Head) -eq $base -and (Live) -eq $base) '85번 코드로 돌고 있음'
Check ((Sql "print(c.execute('select name,rb_new from customers').fetchall())") -match 'new-value') '새 버전에서 쓴 자료가 남음'
Check ((Backups) -eq $b0 + 1) '백업이 하나 더 생김'
Check (-not (Get-ChildItem $env:TEMP -Filter 'solbox-rollback-*' -ErrorAction SilentlyContinue)) '임시 파일을 치움'

Write-Host '===== 3) 한 번 더 ====='
$o = @(RunPaste $true)
Check ($o[-1] -like '정상 (이미 85번*' -and (Live) -eq $base -and (Backups) -eq $b0 + 1) "그대로 둠: $($o[-1])"

Write-Host '===== 4) 직접 고친 파일이 있음 ====='
git -C $root reset -q --hard $new; Add-Content "$app\README.md" 'x'
$o = @(RunPaste $true)
Check ($o[-1] -like '문제 있음: *직접 고친 파일이 1개*' -and (Head) -eq $new -and (Live) -eq $base) "멈추고 서버를 건드리지 않음: $($o[-1])"
git -C $root checkout -q -- .

Write-Host '===== 5) 새 버전이 아예 켜지지 않음 ====='
$null = Ctl 'Stop'
Add-Content "$app\app\main.py" "`nraise RuntimeError('broken')"; git -C $root commit -qam '켜지지 않는 버전'
$task = Get-ScheduledTask -TaskName 'SolutionBox'; Remove-Item "$app\data\run\stop" -ErrorAction SilentlyContinue; Start-ScheduledTask -TaskName 'SolutionBox'; Start-Sleep 12
Check ((Live) -eq '') '켜지지 않는 상태'
$o = @(RunPaste $true)
Check ($o[-1] -like '정상 (85번까지*' -and (Live) -eq $base) "켜지지 않던 솔박스가 85번으로 켜짐: $($o[-1])"
Check ((Sql "print(c.execute('select name from customers').fetchall())") -match 'CI-A') '자료가 남음'

Write-Host '===== 5-1) 백업을 만들지 못함 ====='
git -C $root reset -q --hard $new
Rename-Item "$app\backups" 'backups.keep'; Set-Content "$app\backups" 'x'
$o = @(RunPaste $true)
Check ($o[-1] -like '문제 있음: 백업을 만들지 못해 원래 버전*켜져 있어요*' -and (Head) -eq $new -and (Live) -eq $new) "원래 버전으로 두고 켬: $($o[-1])"
Remove-Item "$app\backups"; Rename-Item "$app\backups.keep" 'backups'

Write-Host '===== 5-2) 인증서로 도는 서버 (회사 PC 처럼 https) ====='
$null = Ctl 'Stop'
Push-Location $app; $mc = @(& $py -m app.cli make-cert --host localhost 2>&1 | ForEach-Object { "$_" }); Pop-Location
$add = ($mc | Where-Object { $_ -like 'ssl_*file*' }) -join "`r`n"
Check ($add -match 'ssl_certfile' -and $add -match 'ssl_keyfile') '인증서를 만듦'
[IO.File]::AppendAllText("$app\config.toml", "$add`r`n", (New-Object Text.UTF8Encoding($false)))
$null = Ctl 'Start'
$o = @(RunPaste $true)
Check ($o[-1] -like '정상 (85번까지*' -and (Head) -eq $base) "https 서버도 확인함: $($o[-1])"

Write-Host '===== 6) 아직 85번보다 앞선 PC ====='
git -C $root reset -q --hard "$base~1"; $h = Head
$o = @(RunPaste $true)
Check ($o[-1] -like '문제 있음: *되돌릴 것이 없어요*' -and (Head) -eq $h) "바꾸지 않음: $($o[-1])"
Check (-not (($o -join "`n") -match 'ci-secret')) '설정 값은 출력하지 않음'
$null = Ctl 'Stop'
Write-Host ''; Write-Host "실패 $fail 개"
if ($fail) { Get-Content "$app\data\logs\server-console.log" -Encoding UTF8 -Tail 40 -ErrorAction SilentlyContinue; exit 1 }
