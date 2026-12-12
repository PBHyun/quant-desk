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

  $UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
  foreach ($p in $Pages) {
    $r = Invoke-WebRequest $p.url -UserAgent $UA -UseBasicParsing -Headers @{ 'Accept-Language' = 'en-US,en;q=0.9' } -TimeoutSec 60
    $tables = [regex]::Matches($r.Content, '<table[\s\S]*?</table>') | ForEach-Object { $_.Value }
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
    Write-Log "OK $($p.name): 표 $($tables.Count)개, $($html.Length)자 업로드"
  }
}
catch {
  Write-Log "실패: $($_.Exception.Message)"
  exit 1
}
