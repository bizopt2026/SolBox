# SAP 계정을 이 PC 의 Windows 자격 증명 관리자에 저장한다 (2026-12-23). SAP 를 받는 PC 에서, SAP 받기 작업이 도는 Windows 계정으로 실행한다.
# 솔박스 서버 PC 라면 웹 화면(관리 > 시스템 "SAP 계정")에서도 된다. 같은 자리에 저장한다.
#   .\scripts\sap_account.ps1            저장 여부와 바꾼 때만 보기 (비밀번호는 보이지 않는다)
#   .\scripts\sap_account.ps1 -Save      저장하거나 바꾸기 (Windows 입력 창이 뜬다. 명령줄에 비밀번호를 적지 않는다)
#   .\scripts\sap_account.ps1 -Remove    지우기 (그 뒤에는 미리 로그인해 둔 SAP 창을 쓴다)
# 저장한 뒤 이 폴더의 sap-config.ini 에 PASSWD 가 남아 있으면 비운다 (다른 줄은 그대로).
# 주의: Linux에서 작성되어 실행 검증이 되지 않았습니다. 처음 실행할 때 내용을 확인하세요.
param([switch]$Save, [switch]$Remove)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "sap_credential.ps1")
$ini = Join-Path (Split-Path -Parent $PSScriptRoot) "sap-config.ini"

function Test-PlainPassword {
    if (-not (Test-Path $ini)) { return $false }
    return [bool]([System.IO.File]::ReadAllLines($ini, [System.Text.Encoding]::Unicode) -match '^\s*PASSWD\s*=\s*\S')
}
function Clear-PlainPassword {
    # 제자리에 덮어써 파일 권한을 그대로 둔다 (UTF-16 LE, 표식 포함)
    $lines = [System.IO.File]::ReadAllLines($ini, [System.Text.Encoding]::Unicode) -replace '^(\s*PASSWD\s*=).*$', '$1'
    [System.IO.File]::WriteAllLines($ini, [string[]]$lines, (New-Object System.Text.UnicodeEncoding($false, $true)))
}

if ($Save) {
    $c = Get-Credential -Message "SAP 아이디와 비밀번호를 넣어 주세요. 이 PC 의 $env:USERNAME 계정에만 저장해요."
    if ($null -eq $c) { Write-Host "저장하지 않았어요."; return }
    [SolBox.SapCred]::Save($SapCredTarget, $c.UserName.TrimStart("\"), $c.Password)
    Write-Host "저장했어요. 다음 SAP 받기부터 써요."
    if (Test-PlainPassword) {
        Clear-PlainPassword
        if (Test-PlainPassword) { Write-Host "sap-config.ini 의 비밀번호를 비우지 못했어요. 메모장으로 열어 PASSWD= 뒤를 지워 주세요." -ForegroundColor Yellow }
        else { Write-Host "sap-config.ini 에 있던 비밀번호는 비웠어요." }
    }
    return
}
if ($Remove) {
    if ([SolBox.SapCred]::Remove($SapCredTarget)) { Write-Host "저장한 SAP 계정을 지웠어요." } else { Write-Host "저장된 SAP 계정이 없어요." }
    return
}
$at = [SolBox.SapCred]::WrittenAt($SapCredTarget)
if ($at) { Write-Host "저장됨: $($at.ToString('yyyy-MM-dd HH:mm')) 에 바꿈 (Windows 계정 $env:USERNAME)" }
else { Write-Host "저장 안 됨 (Windows 계정 $env:USERNAME). 저장: .\scripts\sap_account.ps1 -Save" }
if (Test-PlainPassword) { Write-Host "sap-config.ini 에 비밀번호가 글자 그대로 남아 있어요. -Save 로 저장하면 비워요." -ForegroundColor Yellow }
