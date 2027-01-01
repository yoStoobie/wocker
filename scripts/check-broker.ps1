param([Parameter(Mandatory)][string]$Binary)

$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run this check as an administrator on a disposable Windows host.'
}
if (Get-Service -Name Titan,Wocker -ErrorAction SilentlyContinue) {
    throw 'The host already has a Titan or legacy Wocker service.'
}
$source = Get-Item -LiteralPath $Binary
if ($source.PSIsContainer -or $source.Extension -ne '.exe') { throw 'Expected the built Titan executable.' }
$root = Join-Path $env:ProgramFiles "Titan-smoke-$([guid]::NewGuid())"
$exe = Join-Path $root 'titan.exe'
$policy = Join-Path $root 'projects.json'
$requestFile = Join-Path $root 'request.json'
$created = $false
New-Item -ItemType Directory -Path $root | Out-Null
try {
    Copy-Item -LiteralPath $source.FullName -Destination $exe
    @{ allowed = @($identity.User.Value) } | ConvertTo-Json | Set-Content -LiteralPath $policy -Encoding Ascii
    $command = '"{0}" broker-service "{1}"' -f $exe, $policy
    New-Service -Name Titan -BinaryPathName $command -StartupType Manual | Out-Null
    $created = $true
    Start-Service -Name Titan

    foreach ($item in @(@('allowed', 'OK', 0), @('another-project', 'FORBIDDEN', 1))) {
        $response = & $exe broker-status $item[0] | ConvertFrom-Json
        if ($LASTEXITCODE -ne $item[2] -or $response.code -ne $item[1] -or !$response.live -or
            $response.providerReady -or $response.PSObject.Properties.Name -contains 'handle') {
            throw "Unexpected broker response for $($item[0])."
        }
        Write-Output "PASS $($response.code)"
        Start-Sleep -Milliseconds 100
    }

    $request = @{
        version = 1
        operation = 'acquire'
        project = 'allowed'
        reservation = @{ attempt = 'smoke'; key = 'smoke-1'; budget = @{ cpu = 2; memoryMiB = 4096; scratchMiB = 8192 } }
    }
    $request | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $requestFile -Encoding Ascii
    $first = & $exe broker-request $requestFile | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0 -or $first.code -ne 'OK' -or $first.handle.state -ne 'reserved') {
        throw 'Broker failed to reserve the test slot.'
    }
    Start-Sleep -Milliseconds 100
    $replay = & $exe broker-request $requestFile | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0 -or !$replay.handle -or
        (ConvertTo-Json $replay.handle -Compress) -ne (ConvertTo-Json $first.handle -Compress)) {
        throw 'Broker failed to replay the original lease.'
    }
    Start-Sleep -Milliseconds 100
    $request.reservation.key = 'smoke-2'
    $request | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $requestFile -Encoding Ascii
    $capacity = & $exe broker-request $requestFile | ConvertFrom-Json
    if ($LASTEXITCODE -ne 1 -or $capacity.code -ne 'CAPACITY_UNAVAILABLE' -or !$capacity.retryable) {
        throw 'Broker admitted another reservation while the test slot was occupied.'
    }
    Write-Output 'PASS reservation, replay and capacity refusal'

    Restart-Service -Name Titan
    $request.reservation.key = 'smoke-1'
    $request | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $requestFile -Encoding Ascii
    $recovered = & $exe broker-request $requestFile | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0 -or !$recovered.handle -or
        (ConvertTo-Json $recovered.handle -Compress) -ne (ConvertTo-Json $first.handle -Compress)) {
        throw 'Broker restart lost or replaced the persisted reservation.'
    }
    Start-Sleep -Milliseconds 100
    $watch = @{
        version = 1
        operation = 'watch'
        project = 'allowed'
        target = @{ environmentId = $first.handle.environmentId; generation = $first.handle.generation }
        after = 100
    }
    $watch | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $requestFile -Encoding Ascii
    $response = & $exe broker-request $requestFile | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0 -or !$response.watch.reset -or
        $response.watch.handle.environmentId -ne $first.handle.environmentId) {
        throw 'Broker restart returned the wrong lease snapshot.'
    }
    Write-Output 'PASS restart recovery and cursor reset'
}
finally {
    if ($created) {
        Stop-Service -Name Titan -ErrorAction SilentlyContinue
        & "$env:SystemRoot/System32/sc.exe" delete Titan | Out-Null
        if ($LASTEXITCODE) { throw 'Could not remove the smoke service.' }
        $deadline = [datetime]::UtcNow.AddSeconds(10)
        while ((Get-Service -Name Titan -ErrorAction SilentlyContinue) -and [datetime]::UtcNow -lt $deadline) {
            Start-Sleep -Milliseconds 100
        }
        if (Get-Service -Name Titan -ErrorAction SilentlyContinue) { throw 'Smoke service deletion is pending.' }
    }
    foreach ($file in @($exe, $policy, $requestFile, (Join-Path $root 'projects.sqlite'))) {
        if (Test-Path -LiteralPath $file -PathType Leaf) { Remove-Item -LiteralPath $file }
    }
    Remove-Item -LiteralPath $root
}
