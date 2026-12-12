# Quant Desk · ICI 업로더 설치 (한 번만 실행)
# 1) GitHub 토큰을 %USERPROFILE%\.quantdesk\github_token.txt 에 저장
# 2) ici_upload.ps1 을 같은 폴더로 복사
# 3) 작업 스케줄러에 '매일 10:00 (꺼져 있었으면 켜진 뒤)' 실행 등록
# 4) 한 번 바로 실행해서 확인
$ErrorActionPreference = 'Stop'
$Dir = Join-Path $env:USERPROFILE '.quantdesk'
New-Item -ItemType Directory -Force -Path $Dir | Out-Null

$tokFile = Join-Path $Dir 'github_token.txt'
if (-not (Test-Path $tokFile)) {
  Write-Host "GitHub 토큰을 붙여 넣고 Enter (입력해도 화면에는 안 보입니다):"
  $sec = Read-Host -AsSecureString
  $plain = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
  Set-Content -Path $tokFile -Value $plain.Trim() -Encoding ASCII -NoNewline
  # 이 PC 사용자만 읽을 수 있게
  icacls $tokFile /inheritance:r /grant:r "$($env:USERNAME):(R,W)" | Out-Null
  Write-Host "토큰 저장: $tokFile"
}

$src = Join-Path $PSScriptRoot 'ici_upload.ps1'
$dst = Join-Path $Dir 'ici_upload.ps1'
Copy-Item $src $dst -Force

$action   = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$dst`""
$trigger  = New-ScheduledTaskTrigger -Daily -At 10:00
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
Register-ScheduledTask -TaskName 'QuantDesk ICI 업로더' -Action $action -Trigger $trigger -Settings $settings -Description 'ICI 주간 펀드흐름·MMF 표를 GitHub ici-raw 브랜치에 업로드' -Force | Out-Null
Write-Host "작업 스케줄러 등록: 매일 10:00 (PC가 꺼져 있었으면 켜진 뒤 실행)"

Write-Host "지금 한 번 실행합니다..."
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $dst
Write-Host "`n완료. 기록: $(Join-Path $Dir 'ici_upload.log')"
Read-Host "Enter 를 누르면 창이 닫힙니다"
