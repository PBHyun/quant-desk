# Quant Desk · ICI 원본 업로더 (집 PC용)
# ICI(ici.org)가 GitHub 서버의 접속을 막아서(403), 집 인터넷으로 ICI 주간 표를 받아
# GitHub 저장소의 ici-raw 브랜치에 올립니다. 대시보드는 이 파일을 먼저 읽습니다.
# - 표(<table>) 부분만 올립니다 (페이지 나머지는 버림)
# - 토큰은 %USERPROFILE%\.quantdesk\github_token.txt 에만 저장 (저장소에 올리지 않음)
# - 주문·계좌와 무관, 읽기 → 업로드만 합니다
$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Repo   = 'PBHyun/quant-desk'
$Branch = 'ici-raw'
$Dir    = Join-Path $env:USERPROFILE '.quantdesk'
$Log    = Join-Path $Dir 'ici_upload.log'
$Pages  = @(
  @{ name = 'combined_flows'; url = 'https://www.ici.org/research/stats/combined_flows' },
  @{ name = 'mmf';            url = 'https://www.ici.org/research/stats/mmf' }
)

function Write-Log($msg) {
  $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $msg"
  Write-Host $line
  Add-Content -Path $Log -Value $line -Encoding UTF8
}

# ICI 는 브라우저가 아닌 요청을 403 으로 막는 경우가 있어 3단계로 시도:
# 1) PowerShell  2) Windows 기본 curl  3) PC 에 설치된 Edge/Chrome 을 화면 없이(headless) 띄워 페이지 받기
$UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0'
$ACCEPT = 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8'
function Get-Page($url) {
  $ErrorActionPreference = 'Continue'   # Edge/curl 이 stderr 에 쓰는 메시지로 스크립트가 멈추지 않게 (이 함수 안에서만)
  $why = @()
  try {
    $r = Invoke-WebRequest $url -ErrorAction Stop -UserAgent $UA -UseBasicParsing -TimeoutSec 60 -Headers @{ Accept = $ACCEPT; 'Accept-Language' = 'en-US,en;q=0.9'; 'Upgrade-Insecure-Requests' = '1' }
    if ($r.Content -match '<table') { return @($r.Content, 'PowerShell') }
    $why += 'PowerShell: 표 없음'
  } catch { $why += "PowerShell: $($_.Exception.Message)" }

  $curl = Join-Path $env:SystemRoot 'System32\curl.exe'
  if (Test-Path $curl) {
    $out = (& $curl -s -L --compressed --max-time 60 -A $UA -H "Accept: $ACCEPT" -H 'Accept-Language: en-US,en;q=0.9' -w '\n%{http_code}' $url 2>$null) -join "`n"
    if ($out -match '<table') { return @($out, 'curl') }
    $why += "curl: HTTP $(($out -split "`n")[-1])"
  }

  $browsers = @(
    (Join-Path ${env:ProgramFiles(x86)} 'Microsoft\Edge\Application\msedge.exe'),
    (Join-Path $env:ProgramFiles 'Microsoft\Edge\Application\msedge.exe'),
    (Join-Path $env:ProgramFiles 'Google\Chrome\Application\chrome.exe'),
    (Join-Path $env:LOCALAPPDATA 'Google\Chrome\Application\chrome.exe')
  ) | Where-Object { $_ -and (Test-Path $_) }
  foreach ($b in $browsers) {
    $prof = Join-Path $env:TEMP 'quantdesk_headless'
    $out = (& $b --headless --disable-gpu --no-first-run --no-default-browser-check "--user-data-dir=$prof" "--user-agent=$UA" --virtual-time-budget=8000 --dump-dom $url 2>$null) -join "`n"
    if ($out -match '<table') { return @($out, (Split-Path $b -Leaf)) }
    $why += "$(Split-Path $b -Leaf): 표 없음"
  }
  throw "ICI 페이지를 받지 못함 ($url) — $($why -join ' / ')"
}

try {
  $Token = (Get-Content (Join-Path $Dir 'github_token.txt') -Raw).Trim()
  $H = @{
    Authorization          = "Bearer $Token"
    'User-Agent'           = 'quantdesk-ici-uploader'
    Accept                 = 'application/vnd.github+json'
    'X-GitHub-Api-Version' = '2022-11-28'
  }
  $api = "https://api.github.com/repos/$Repo"

  # ici-raw 브랜치가 없으면 main 기준으로 만듦
  try { Invoke-RestMethod "$api/branches/$Branch" -Headers $H | Out-Null }
  catch {
    $main = Invoke-RestMethod "$api/git/ref/heads/main" -Headers $H
    $body = @{ ref = "refs/heads/$Branch"; sha = $main.object.sha } | ConvertTo-Json
    Invoke-RestMethod "$api/git/refs" -Method Post -Headers $H -Body $body -ContentType 'application/json' | Out-Null
    Write-Log "브랜치 $Branch 생성"
  }

  foreach ($p in $Pages) {
    $got = Get-Page $p.url
    $tables = [regex]::Matches($got[0], '<table[\s\S]*?</table>') | ForEach-Object { $_.Value }
    if (-not $tables) { throw "$($p.name): 표를 찾지 못함 (ICI 페이지 구조 변경?)" }
    $stamp = "<!-- quantdesk-fetched $(Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK') from $($p.url) -->"
    $html  = "$stamp`n<html><body>`n$($tables -join "`n")`n</body></html>`n"

    $path = "$($p.name).html"
    $sha = $null
    try { $sha = (Invoke-RestMethod "$api/contents/$path`?ref=$Branch" -Headers $H).sha } catch {}
    $b64  = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($html))
    $body = @{ message = "ici-raw: $path $(Get-Date -Format 'yyyy-MM-dd HH:mm') KST"; content = $b64; branch = $Branch }
    if ($sha) { $body.sha = $sha }
    Invoke-RestMethod "$api/contents/$path" -Method Put -Headers $H -Body ($body | ConvertTo-Json) -ContentType 'application/json' | Out-Null
    Write-Log "OK $($p.name): 표 $($tables.Count)개, $($html.Length)자 업로드 (받은 방법: $($got[1]))"
  }
}
catch {
  Write-Log "실패: $($_.Exception.Message)"
  exit 1
}
