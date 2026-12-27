param([ValidatePattern('^[A-Za-z0-9-]*$')][string]$OutputSuffix = '')

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$app = Join-Path $root 'app'
$compiler = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
if (!(Test-Path -LiteralPath $compiler)) {
    $compiler = Join-Path $env:WINDIR 'Microsoft.NET/Framework/v4.0.30319/csc.exe'
}
if (!(Test-Path -LiteralPath $compiler)) { throw 'Windows .NET Framework C# compiler is required.' }

$output = Join-Path $root 'outputs'
$temporary = Join-Path ([IO.Path]::GetTempPath()) ('metro-planner-' + [guid]::NewGuid().ToString('N') + '.zip')
$appName = [string]::Concat([char]0x4E0A,[char]0x6D77,[char]0x516C,[char]0x5171,[char]0x4EA4,[char]0x901A,[char]0x51FA,[char]0x884C,[char]0x89C4,[char]0x5212)
$exe = Join-Path $output ($appName + $OutputSuffix + '.exe')
[IO.Directory]::CreateDirectory($output) | Out-Null
$staging = Join-Path $output ('.planner-build-' + [guid]::NewGuid().ToString('N'))
$compiled = Join-Path $staging ([IO.Path]::GetFileName($exe))
Add-Type -AssemblyName System.IO.Compression.FileSystem
Add-Type -AssemblyName System.IO.Compression
try {
    [IO.Directory]::CreateDirectory($staging) | Out-Null
    $zip = [IO.Compression.ZipFile]::Open($temporary, [IO.Compression.ZipArchiveMode]::Create)
    try {
        foreach ($name in @('index.html', 'styles.css')) {
            [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, (Join-Path $app $name), $name) | Out-Null
        }
        foreach ($file in (Get-ChildItem -LiteralPath (Join-Path $app 'src') -Filter '*.js' -File -Recurse)) {
            $relative = $file.FullName.Substring($app.Length + 1).Replace('\', '/')
            [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, $file.FullName, $relative) | Out-Null
        }
        $dataFiles = Get-Content -LiteralPath (Join-Path $app 'static-data.json') -Raw | ConvertFrom-Json
        foreach ($name in $dataFiles) {
            [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, (Join-Path $root "data/$name"), "data/$name") | Out-Null
        }
    } finally { $zip.Dispose() }
    $framework = Split-Path -Parent $compiler
    $references = @('System.Net.Http.dll', 'System.Web.Extensions.dll', 'System.IO.Compression.dll', 'System.Windows.Forms.dll', 'System.Drawing.dll') |
        ForEach-Object { '/reference:' + (Join-Path $framework $_) }
    & $compiler /nologo /target:winexe /optimize+ /codepage:65001 "/out:$compiled" "/resource:$temporary,planner.assets,private" @references (Join-Path $app 'desktop/WebLauncher.cs')
    if ($LASTEXITCODE -ne 0) { throw 'Desktop build failed.' }
    if ([IO.File]::Exists($exe)) { [IO.File]::Replace($compiled, $exe, [NullString]::Value) }
    else { [IO.File]::Move($compiled, $exe) }
    Get-Item -LiteralPath $exe | Select-Object FullName,Length
} finally {
    if (Test-Path -LiteralPath $compiled) { Remove-Item -LiteralPath $compiled }
    if (Test-Path -LiteralPath $staging) { [IO.Directory]::Delete($staging) }
    if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary }
}
