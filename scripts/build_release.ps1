$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$Py = Join-Path $Root ".venv\Scripts\python.exe"
$PyInstaller = Join-Path $Root ".venv\Scripts\pyinstaller.exe"
$Csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"

Write-Host "[1/5] Generating app_icon.ico..."
& $Py (Join-Path $Root "scripts\generate_assets.py")

Write-Host "[2/5] Running verification test suite..."
& $Py -m unittest discover -s (Join-Path $Root "tests") -v

Write-Host "[3/5] Compiling native Uninstall.exe..."
New-Item -ItemType Directory -Force -Path (Join-Path $Root "dist") | Out-Null
& $Csc /nologo /target:winexe /out:(Join-Path $Root "dist\Uninstall.exe") /win32icon:(Join-Path $Root "app_icon.ico") (Join-Path $Root "Uninstall.cs")

Write-Host "[4/5] Building standalone TouchCast.exe..."
& $PyInstaller --noconfirm --clean (Join-Path $Root "TouchCast.spec")

Write-Host "[5/5] Building TouchCastSetup.exe & Portable ZIP..."
& $PyInstaller --noconfirm --clean (Join-Path $Root "TouchCastSetup.spec")

$StageDir = Join-Path $Root "build\portable_stage"
Remove-Item $StageDir -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $StageDir | Out-Null
Copy-Item (Join-Path $Root "dist\TouchCast.exe"), `
          (Join-Path $Root "LICENSE.txt"), `
          (Join-Path $Root "EULA.txt"), `
          (Join-Path $Root "THIRD_PARTY_NOTICES.txt"), `
          (Join-Path $Root "README.md") -Destination $StageDir

$ZipPath = Join-Path $Root "dist\TouchCast-v1.0.0-Portable.zip"
Remove-Item $ZipPath -Force -ErrorAction SilentlyContinue
Compress-Archive -Path "$StageDir\*" -DestinationPath $ZipPath -CompressionLevel Optimal

Write-Host "Build complete! Artifacts in $Root\dist"
