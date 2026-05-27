param(
    [string]$DownloadDirectory = "",
    [ValidateSet("x64", "arm64")]
    [string]$Architecture = "x64",
    [switch]$Install
)

$ErrorActionPreference = "Stop"

if ($PSVersionTable.PSEdition -ne "Desktop" -and -not $IsWindows) {
    throw "This script only supports Windows."
}

$officialDownloadUrl = "https://inkscape.org/release/"
$packageId = "Inkscape.Inkscape"

function Find-InkscapeExecutable {
    $commands = @(
        Get-Command inkscape.exe -ErrorAction SilentlyContinue,
        Get-Command inkscape -ErrorAction SilentlyContinue
    )
    foreach ($command in $commands) {
        if ($command -and $command.Source -and (Test-Path $command.Source)) {
            return Get-Item $command.Source
        }
    }

    $candidatePaths = @(
        (Join-Path $env:ProgramFiles "Inkscape\bin\inkscape.exe"),
        (Join-Path $env:ProgramFiles "Inkscape\inkscape.exe")
    )

    if (${env:ProgramFiles(x86)}) {
        $candidatePaths += @(
            (Join-Path ${env:ProgramFiles(x86)} "Inkscape\bin\inkscape.exe"),
            (Join-Path ${env:ProgramFiles(x86)} "Inkscape\inkscape.exe")
        )
    }
    if ($env:LOCALAPPDATA) {
        $candidatePaths += @(
            (Join-Path $env:LOCALAPPDATA "Programs\Inkscape\bin\inkscape.exe"),
            (Join-Path $env:LOCALAPPDATA "Programs\Inkscape\inkscape.exe")
        )
    }

    foreach ($path in $candidatePaths) {
        if ($path -and (Test-Path $path)) {
            return Get-Item $path
        }
    }

    $searchRoots = @()
    foreach ($base in @($env:ProgramFiles, ${env:ProgramFiles(x86)}, (Join-Path $env:LOCALAPPDATA "Programs"))) {
        if ($base -and (Test-Path $base)) {
            $searchRoots += Get-ChildItem -Path $base -Directory -Filter "Inkscape*" -ErrorAction SilentlyContinue
        }
    }

    foreach ($root in $searchRoots) {
        $found = Get-ChildItem -Path $root.FullName -Recurse -File -Filter "inkscape.exe" -ErrorAction SilentlyContinue |
            Select-Object -First 1
        if ($found) {
            return $found
        }
    }

    return $null
}

function Add-UserPathEntry {
    param([Parameter(Mandatory = $true)][string]$Directory)

    $resolved = (Resolve-Path $Directory).Path.TrimEnd("\")
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    $entries = @()
    if (-not [string]::IsNullOrWhiteSpace($userPath)) {
        $entries = $userPath -split ";" | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }
    }

    $alreadyExists = $false
    foreach ($entry in $entries) {
        $expanded = [Environment]::ExpandEnvironmentVariables($entry).TrimEnd("\")
        if ([string]::Equals($entry.TrimEnd("\"), $resolved, [System.StringComparison]::OrdinalIgnoreCase) -or
            [string]::Equals($expanded, $resolved, [System.StringComparison]::OrdinalIgnoreCase)) {
            $alreadyExists = $true
            break
        }
    }

    if ($alreadyExists) {
        Write-Host "User Path already contains: $resolved"
        return
    }

    if ([string]::IsNullOrWhiteSpace($userPath)) {
        $newPath = $resolved
    }
    else {
        $newPath = $userPath.TrimEnd(";") + ";" + $resolved
    }

    [Environment]::SetEnvironmentVariable("Path", $newPath, "User")

    $processPathEntries = $env:Path -split ";" | ForEach-Object {
        [Environment]::ExpandEnvironmentVariables($_).TrimEnd("\")
    }
    if ($processPathEntries -notcontains $resolved) {
        $env:Path = $env:Path.TrimEnd(";") + ";" + $resolved
    }

    Write-Host "Added to user Path: $resolved"
}

function Set-InkscapeEnvironment {
    param([Parameter(Mandatory = $true)][System.IO.FileInfo]$InkscapeExe)

    $exePath = $InkscapeExe.FullName
    $binDirectory = $InkscapeExe.Directory.FullName

    [Environment]::SetEnvironmentVariable("INKSCAPE_EXE", $exePath, "User")
    $env:INKSCAPE_EXE = $exePath
    Add-UserPathEntry -Directory $binDirectory

    Write-Host "Set user environment variable INKSCAPE_EXE=$exePath"
    Write-Host "Restart open terminals or applications to pick up the updated user environment."
}

if ([string]::IsNullOrWhiteSpace($DownloadDirectory)) {
    $repoRoot = Split-Path -Parent $PSScriptRoot
    $DownloadDirectory = Join-Path $repoRoot "downloads\inkscape"
}

$winget = Get-Command winget -ErrorAction SilentlyContinue
if (-not $winget) {
    Write-Host "winget was not found on this computer."
    Write-Host "Please download Inkscape from the official page:"
    Write-Host $officialDownloadUrl
    Start-Process $officialDownloadUrl
    exit 1
}

New-Item -ItemType Directory -Force -Path $DownloadDirectory | Out-Null

Write-Host "Downloading Inkscape installer via winget..."
Write-Host "Package: $packageId"
Write-Host "Architecture: $Architecture"
Write-Host "Output: $DownloadDirectory"

$arguments = @(
    "download",
    "--id", $packageId,
    "-e",
    "--source", "winget",
    "--architecture", $Architecture,
    "--download-directory", $DownloadDirectory,
    "--accept-source-agreements",
    "--accept-package-agreements"
)

& $winget.Source @arguments
if ($LASTEXITCODE -ne 0) {
    throw "winget download failed with exit code $LASTEXITCODE."
}

$installer = Get-ChildItem -Path $DownloadDirectory -Recurse -File -Include *.msi, *.exe |
    Sort-Object LastWriteTime -Descending |
    Select-Object -First 1

if (-not $installer) {
    throw "No installer was found under $DownloadDirectory."
}

Write-Host "Downloaded: $($installer.FullName)"

if ($Install) {
    Write-Host "Starting installer..."
    if ($installer.Extension -ieq ".msi") {
        Start-Process msiexec.exe -ArgumentList @("/i", "`"$($installer.FullName)`"") -Wait
    }
    else {
        Start-Process -FilePath $installer.FullName -Wait
    }
}
else {
    Write-Host "Run this command to install it later:"
    Write-Host "  Start-Process `"$($installer.FullName)`""
}

if ($Install) {
    $inkscapeExe = Find-InkscapeExecutable
    if (-not $inkscapeExe) {
        throw "Installation finished, but inkscape.exe was not found. Please add the Inkscape install directory to Path manually."
    }

    Set-InkscapeEnvironment -InkscapeExe $inkscapeExe
}
