param([Parameter(Mandatory)][string]$Binary)

$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run this check as an administrator on a disposable Windows host.'
}
if (Get-Service -Name Wocker -ErrorAction SilentlyContinue) {
    throw 'The host already has a Wocker service.'
}
$source = Get-Item -LiteralPath $Binary
if ($source.PSIsContainer -or $source.Extension -ne '.exe') { throw 'Expected the built Wocker executable.' }
$root = Join-Path $env:ProgramFiles "Wocker-smoke-$([guid]::NewGuid())"
$exe = Join-Path $root 'wocker.exe'
$policy = Join-Path $root 'projects.json'
$created = $false
New-Item -ItemType Directory -Path $root | Out-Null
try {
    Copy-Item -LiteralPath $source.FullName -Destination $exe
    @{ allowed = @($identity.User.Value) } | ConvertTo-Json | Set-Content -LiteralPath $policy -Encoding Ascii
    $command = '"{0}" broker-service "{1}"' -f $exe, $policy
    New-Service -Name Wocker -BinaryPathName $command -StartupType Manual | Out-Null
    $created = $true
    Start-Service -Name Wocker

    foreach ($item in @(@('allowed', 'STARTING', 0), @('another-project', 'FORBIDDEN', 1))) {
        $response = & $exe broker-status $item[0] | ConvertFrom-Json
        if ($LASTEXITCODE -ne $item[2] -or $response.code -ne $item[1] -or !$response.live -or
            $response.providerReady -or $response.PSObject.Properties.Name -contains 'handle') {
            throw "Unexpected broker response for $($item[0])."
        }
        Write-Output "PASS $($response.code)"
        Start-Sleep -Milliseconds 100
    }
}
finally {
    if ($created) {
        Stop-Service -Name Wocker -ErrorAction SilentlyContinue
        & "$env:SystemRoot/System32/sc.exe" delete Wocker | Out-Null
        if ($LASTEXITCODE) { throw 'Could not remove the smoke service.' }
        $deadline = [datetime]::UtcNow.AddSeconds(10)
        while ((Get-Service -Name Wocker -ErrorAction SilentlyContinue) -and [datetime]::UtcNow -lt $deadline) {
            Start-Sleep -Milliseconds 100
        }
        if (Get-Service -Name Wocker -ErrorAction SilentlyContinue) { throw 'Smoke service deletion is pending.' }
    }
    foreach ($file in @($exe, $policy)) {
        if (Test-Path -LiteralPath $file -PathType Leaf) { Remove-Item -LiteralPath $file }
    }
    Remove-Item -LiteralPath $root
}
