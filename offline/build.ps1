<#
Builds the offline bundle: one zip with everything the app needs on a Windows PC
that has no internet (Python, libraries, Tesseract installer, Greek models).

Run it on a trusted Windows PC that HAS internet. Nothing needs to be installed there:
    double-click build-offline-bundle.bat   (in the project folder)

Every download is pinned to an exact version and checked against a SHA-256 hash:
the hashes below, and requirements-lock.txt for the Python libraries. If any file
does not match, the build stops. Only prebuilt packages are used (nothing is compiled).

Output (in .\dist):
    greek-docs-ocr-offline.zip            copy this to the offline PC
    greek-docs-ocr-offline.zip.sha256.txt its SHA-256, to check the copy arrived intact
#>
param([string]$OutDir = (Join-Path $PSScriptRoot "..\dist"))

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # the progress bar makes downloads very slow in PowerShell 5
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

# ---------------------------------------------------------------------------
# Pinned inputs. To update one, change the URL and the hash together.
# ---------------------------------------------------------------------------
# Official CPython for Windows, published by the Python Software Foundation on nuget.org.
$Python = @{
    Url    = "https://api.nuget.org/v3-flatcontainer/python/3.13.17/python.3.13.17.nupkg"
    Sha256 = "dce409744b088f94c6e37ba41f8100c384c27e029e843237364c602d30d475e5"
}
# Tesseract for Windows, built by UB Mannheim (the build the Tesseract project points to).
$Tesseract = @{
    Url    = "https://github.com/UB-Mannheim/tesseract/releases/download/v5.4.0.20240606/tesseract-ocr-w64-setup-5.4.0.20240606.exe"
    Sha256 = "c885fff6998e0608ba4bb8ab51436e1c6775c2bafc2559a19b423e18678b60c9"
}
# Tesseract's official models (tessdata_fast 4.1.0). Byte-identical to the ones the
# accuracy numbers in README.md were measured with.
$Models = @(
    @{ Name = "ell.traineddata"; Sha256 = "4fba8a0b461038d51f1c20d043d4f2ac38c4e778f1b90830847f7bd8fa3ba726" },
    @{ Name = "eng.traineddata"; Sha256 = "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2" },
    @{ Name = "osd.traineddata"; Sha256 = "9cf5d576fcc47564f11265841e5ca839001e7e6f38ff7f7aacf46d15a96b00ff" }
)
$ModelsBaseUrl = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0"

# ---------------------------------------------------------------------------

function Get-Verified([string]$Url, [string]$Sha256, [string]$Path) {
    if (Test-Path -LiteralPath $Path) {
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash -eq $Sha256) {
            Write-Host "  already downloaded, SHA-256 OK: $(Split-Path -Leaf $Path)"
            return
        }
        Remove-Item -LiteralPath $Path -Force
    }
    Write-Host "  downloading $Url"
    Invoke-WebRequest -Uri $Url -OutFile $Path -UseBasicParsing
    $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLower()
    if ($actual -ne $Sha256.ToLower()) {
        Remove-Item -LiteralPath $Path -Force
        throw "SHA-256 MISMATCH for $Url`n  expected $Sha256`n  got      $actual`nThe file was deleted. Do not use this build; report it."
    }
    Write-Host "  SHA-256 OK"
}

$Repo  = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
New-Item -ItemType Directory -Force $OutDir | Out-Null
$OutDir = (Resolve-Path $OutDir).Path
$Name  = "greek-docs-ocr-offline"
$Work  = Join-Path $OutDir $Name
$Cache = Join-Path $OutDir "downloads"
$Zip   = Join-Path $OutDir "$Name.zip"

if (Test-Path $Work) { Remove-Item $Work -Recurse -Force }
if (Test-Path $Zip)  { Remove-Item $Zip -Force }
if (Test-Path "$Zip.sha256.txt") { Remove-Item "$Zip.sha256.txt" -Force }
New-Item -ItemType Directory -Force $Work, $Cache, "$Work\setup", "$Work\tessdata\configs" | Out-Null

$ok = $false
try {
Write-Host "`n[1/5] Python"
$nupkg = Join-Path $Cache "python.zip"   # a .nupkg is a zip; PowerShell 5 only expands *.zip
Get-Verified $Python.Url $Python.Sha256 $nupkg
$tmp = Join-Path $Cache "python-extract"
if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
Expand-Archive -LiteralPath $nupkg -DestinationPath $tmp
Move-Item (Join-Path $tmp "tools") (Join-Path $Work "python")
Remove-Item $tmp -Recurse -Force
$py = Join-Path $Work "python\python.exe"

Write-Host "`n[2/5] Python libraries (exact versions, SHA-256 checked, prebuilt only)"
& $py -E -s -m pip install --disable-pip-version-check --no-cache-dir --no-warn-script-location `
    --require-hashes --only-binary=:all: --no-deps -r (Join-Path $Repo "requirements-lock.txt")
if ($LASTEXITCODE -ne 0) { throw "Installing the Python libraries failed (see above)." }
& $py -E -s -m pip check
if ($LASTEXITCODE -ne 0) { throw "A Python library is missing a dependency (see above)." }
& $py -E -s -m pip uninstall -y --disable-pip-version-check pip | Out-Null   # not needed to run the app

Write-Host "`n[3/5] Tesseract installer and models"
$tessExe = Join-Path $Work ("setup\" + ($Tesseract.Url -split "/")[-1])
Get-Verified $Tesseract.Url $Tesseract.Sha256 $tessExe
foreach ($m in $Models) {
    Get-Verified "$ModelsBaseUrl/$($m.Name)" $m.Sha256 (Join-Path $Work "tessdata\$($m.Name)")
}
Set-Content -LiteralPath (Join-Path $Work "tessdata\configs\tsv") -Value "tessedit_create_tsv 1" -Encoding ASCII

Write-Host "`n[4/5] App"
Copy-Item (Join-Path $Repo "app") (Join-Path $Work "app") -Recurse
Get-ChildItem (Join-Path $Work "app") -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
Copy-Item (Join-Path $Repo "run.py") $Work
Copy-Item (Join-Path $PSScriptRoot "START.bat") $Work
Copy-Item (Join-Path $PSScriptRoot "README.txt") $Work

$commit = "unknown"
try { $c = (git -C $Repo rev-parse HEAD 2>$null); if ($c) { $commit = $c } } catch { }
@(
    "Built:      $((Get-Date).ToString('yyyy-MM-dd HH:mm'))"
    "App commit: $commit"
    "Python:     $($Python.Url)"
    "            sha256 $($Python.Sha256)"
    "Tesseract:  $($Tesseract.Url)"
    "            sha256 $($Tesseract.Sha256)"
    "Models:     $ModelsBaseUrl"
) + ($Models | ForEach-Object { "            sha256 $($_.Sha256)  $($_.Name)" }) +
    "Libraries:  requirements-lock.txt (copied below)" |
    Set-Content -LiteralPath (Join-Path $Work "BUILD-INFO.txt") -Encoding UTF8
Get-Content (Join-Path $Repo "requirements-lock.txt") | Add-Content -LiteralPath (Join-Path $Work "BUILD-INFO.txt") -Encoding UTF8

Write-Host "`n[5/5] Zip"
Compress-Archive -Path $Work -DestinationPath $Zip
$zipHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $Zip).Hash.ToLower()
Set-Content -LiteralPath "$Zip.sha256.txt" -Value "$zipHash  $Name.zip" -Encoding ASCII

$ok = $true
} finally {
    if (-not $ok -and (Test-Path $Work)) { Remove-Item $Work -Recurse -Force }
}

Write-Host "`nDone: $Zip"
Write-Host "SHA-256: $zipHash"
Write-Host "On the offline PC, check the copy with:  certutil -hashfile $Name.zip SHA256"
