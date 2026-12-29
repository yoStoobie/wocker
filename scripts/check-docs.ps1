param([switch]$Smoke, [switch]$Changed)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$files = @(Join-Path $root 'README.md')
if (-not $Smoke) {
    $files += (Get-ChildItem -LiteralPath (Join-Path $root 'docs') -Recurse -Filter '*.md' -File).FullName
}
if ($Changed) {
    $paths = git -C $root diff --name-only --no-renames origin/dev...HEAD
    if ($LASTEXITCODE -eq 0 -and $paths -and -not ($paths -match '^(?!docs/.*\.md$|README\.md$)')) {
        $missing = $paths | Where-Object { -not (Test-Path -LiteralPath (Join-Path $root $_)) }
        if (-not $missing) { $files = $paths | ForEach-Object { Join-Path $root $_ } }
    }
}

foreach ($file in $files) {
    $body = Get-Content -LiteralPath $file -Encoding UTF8 -Raw
    foreach ($link in [regex]::Matches($body, '\]\(([^)]+)\)')) {
        $href = $link.Groups[1].Value
        if ($href -match '^https?://') { continue }
        $path, $anchor = $href -split '#', 2
        if ($path -match '^(?:[\\/]|[a-z]+:)') { throw "Expected a relative path in $file" }
        $target = if ($path) { Join-Path (Split-Path -Parent $file) $path } else { $file }
        if (-not [IO.Path]::GetFullPath($target).StartsWith($root + [IO.Path]::DirectorySeparatorChar)) { throw "External path in $file" }
        if (-not (Test-Path -LiteralPath $target -PathType Leaf)) { throw "Missing link in $file to $href" }
        if ($anchor) {
            if ($target -notlike '*.md') { throw "Expected a Markdown heading in $href" }
            $headings = Get-Content -LiteralPath $target -Encoding UTF8 | Where-Object { $_ -match '^#+ ' }
            if (($headings -replace '^#+ ', '' -replace ' ', '-') -notcontains $anchor) { throw "Missing heading in $file to $href" }
        }
    }
}

$contract = Get-Content -LiteralPath (Join-Path $root 'docs/api/environment-v1.md') -Encoding UTF8 -Raw
$request = [regex]::Match($contract, '(?s)\x60{3}json\s+(.*?)\x60{3}').Groups[1].Value | ConvertFrom-Json
if ($request.version -ne 1 -or $request.workload -ne 'desktop' -or $request.isolation -ne 'machine') {
    throw 'Expected a v1 desktop request with machine isolation'
}
Write-Output "Checked local links in $($files.Count) documents and the v1 desktop request."
