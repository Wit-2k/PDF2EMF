$ErrorActionPreference = "Stop"

if ($PSVersionTable.PSEdition -ne "Desktop" -and -not $IsWindows) {
    throw "This build script only supports Windows."
}

uv run --with pyinstaller pyinstaller `
    -F `
    -w `
    --noconfirm `
    --clean `
    --name Pdf2Emf `
    --paths src `
    --collect-all fitz `
    src\pdf2emf\__main__.py

Write-Host "Built: dist\Pdf2Emf.exe"
