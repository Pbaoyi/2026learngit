param(
  [int]$Port = 8876,
  [switch]$ServeLoop,
  [switch]$ForceDotNet,
  [switch]$NoBrowser
)
$ErrorActionPreference = 'Stop'
$appRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$distRoot = Join-Path $appRoot 'dist'
$indexFile = Join-Path $distRoot 'index.html'
if (-not (Test-Path -LiteralPath $indexFile)) {
  throw "未找到构建产物目录：$distRoot"
}

if ($ServeLoop) {
  $mimeTypes = @{
    '.html'    = 'text/html; charset=utf-8'
    '.js'      = 'application/javascript; charset=utf-8'
    '.css'     = 'text/css; charset=utf-8'
    '.json'    = 'application/json; charset=utf-8'
    '.geojson' = 'application/geo+json; charset=utf-8'
    '.txt'     = 'text/plain; charset=utf-8'
    '.png'     = 'image/png'
    '.jpg'     = 'image/jpeg'
    '.jpeg'    = 'image/jpeg'
    '.svg'     = 'image/svg+xml'
    '.gz'      = 'application/octet-stream'
  }
  $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $Port)
  $listener.Start()
  try {
    while ($true) {
      $client = $listener.AcceptTcpClient()
      try {
        $stream = $client.GetStream()
        $stream.ReadTimeout = 5000
        $reader = New-Object System.IO.StreamReader($stream, [System.Text.Encoding]::ASCII, $false, 1024, $true)
        $requestLine = $reader.ReadLine()
        if ([string]::IsNullOrWhiteSpace($requestLine)) { continue }
        while ($true) {
          $hl = $reader.ReadLine()
          if ([string]::IsNullOrEmpty($hl)) { break }
        }
        $parts = $requestLine.Split(' ')
        $rawUrl = if ($parts.Length -ge 2) { $parts[1] } else { '/' }
        $cleanPath = ($rawUrl -split '\?')[0]
        if ($cleanPath -eq '/') { $cleanPath = '/index.html' }
        $decoded = [System.Uri]::UnescapeDataString($cleanPath).TrimStart('/').Replace('/', '\')
        $fullPath = [System.IO.Path]::GetFullPath((Join-Path $distRoot $decoded))

        if ($fullPath.StartsWith($distRoot + '\', [System.StringComparison]::OrdinalIgnoreCase) -and (Test-Path -LiteralPath $fullPath -PathType Leaf)) {
          $bytes = [System.IO.File]::ReadAllBytes($fullPath)
          $ext = [System.IO.Path]::GetExtension($fullPath).ToLowerInvariant()
          $ct = if ($mimeTypes.ContainsKey($ext)) { $mimeTypes[$ext] } else { 'application/octet-stream' }
          $hdr = "HTTP/1.1 200 OK`r`nContent-Type: $ct`r`nContent-Length: $($bytes.Length)`r`nCache-Control: no-cache`r`nConnection: close`r`n`r`n"
          $hb = [System.Text.Encoding]::ASCII.GetBytes($hdr)
          $stream.Write($hb, 0, $hb.Length)
          if ($parts[0] -ne 'HEAD') { $stream.Write($bytes, 0, $bytes.Length) }
        } else {
          $body = [System.Text.Encoding]::UTF8.GetBytes('Not Found')
          $hdr = "HTTP/1.1 404 Not Found`r`nContent-Type: text/plain; charset=utf-8`r`nContent-Length: $($body.Length)`r`nConnection: close`r`n`r`n"
          $hb = [System.Text.Encoding]::ASCII.GetBytes($hdr)
          $stream.Write($hb, 0, $hb.Length)
          $stream.Write($body, 0, $body.Length)
        }
        $stream.Flush()
      } catch {
      } finally {
        $client.Close()
      }
    }
  } finally {
    $listener.Stop()
  }
  exit 0
}

function Test-GreenChangeReady([int]$p) {
  $tcp = $null
  try {
    $tcp = New-Object System.Net.Sockets.TcpClient
    $ar = $tcp.BeginConnect('127.0.0.1', $p, $null, $null)
    if (-not $ar.AsyncWaitHandle.WaitOne(400, $false)) { return $false }
    $tcp.EndConnect($ar)
    $st = $tcp.GetStream()
    $st.ReadTimeout = 1000
    $req = [System.Text.Encoding]::ASCII.GetBytes("GET /index.html HTTP/1.1`r`nHost: 127.0.0.1`r`nConnection: close`r`n`r`n")
    $st.Write($req, 0, $req.Length)
    $sr = New-Object System.IO.StreamReader($st, [System.Text.Encoding]::UTF8)
    $resp = $sr.ReadToEnd()
    return ($resp.Contains('200 OK') -and $resp.Contains('review-lab.js'))
  } catch {
    return $false
  } finally {
    if ($tcp) { $tcp.Close() }
  }
}

function Test-PortFree([int]$p) {
  try {
    $tl = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $p)
    $tl.Start()
    $tl.Stop()
    return $true
  } catch {
    return $false
  }
}

# 1. Reuse already running server if present
for ($p = $Port; $p -le ($Port + 9); $p++) {
  if (Test-GreenChangeReady $p) {
    $url = "http://127.0.0.1:$p"
    Write-Host "绿地变化分析工具已在运行：$url" -ForegroundColor Green
    if (-not $NoBrowser) { Start-Process $url }
    exit 0
  }
}

# 2. Pick first free port
$chosenPort = 0
for ($p = $Port; $p -le ($Port + 9); $p++) {
  if (Test-PortFree $p) { $chosenPort = $p; break }
}
if ($chosenPort -eq 0) { throw "端口 $Port 至 $($Port+9) 均被占用，请关闭占用程序后重试。" }

# 3. Launch detached windowless background server
$nodePath = $null
if (-not $ForceDotNet) {
  $nodeCmd = Get-Command node -ErrorAction SilentlyContinue
  $nodePath = if ($nodeCmd) { $nodeCmd.Source } else {
    $cached = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe'
    if (Test-Path -LiteralPath $cached) { $cached } else { $null }
  }
}

$outLog = Join-Path $env:TEMP "green-change-$chosenPort.log"
$errLog = Join-Path $env:TEMP "green-change-$chosenPort.err.log"

if ($nodePath) {
  $env:PORT = "$chosenPort"
  Start-Process -FilePath $nodePath -ArgumentList @('scripts/serve.mjs') -WorkingDirectory $appRoot -WindowStyle Hidden -RedirectStandardOutput $outLog -RedirectStandardError $errLog | Out-Null
} else {
  Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File','scripts/start-local.ps1','-ServeLoop','-Port',"$chosenPort") -WorkingDirectory $appRoot -WindowStyle Hidden -RedirectStandardOutput $outLog -RedirectStandardError $errLog | Out-Null
}

$ready = $false
for ($i = 0; $i -lt 40; $i++) {
  Start-Sleep -Milliseconds 150
  if (Test-GreenChangeReady $chosenPort) { $ready = $true; break }
}
if (-not $ready) {
  throw "本地服务未能在端口 $chosenPort 启动，请检查 $errLog"
}

$finalUrl = "http://127.0.0.1:$chosenPort"
Write-Host "绿地变化分析工具启动成功：$finalUrl" -ForegroundColor Green
if (-not $NoBrowser) { Start-Process $finalUrl }
