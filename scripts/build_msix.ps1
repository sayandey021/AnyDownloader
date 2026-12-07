# build_msix.ps1
# This script packages the Flet executable into an MSIX file and signs it with a self-signed certificate.

param(
  [string]$Version = ""
)

$IdentityName = "Saayan.AnyDownloader"
$AppName = "AnyDownloader"
$DisplayName = "Any Downloader"
$PublisherName = "CN=37E2AF47-D2FC-489C-BDC1-02C989A7B989"
$PublisherDisplayName = "SaayanSoft"
$DefaultVersion = "2.0.0.0"
if ([string]::IsNullOrWhiteSpace($Version)) {
  $Version = $DefaultVersion
}
Write-Host "MSIX Package Version: $Version" -ForegroundColor Cyan
$ExePath = "..\dist\AnyDownloaderApp.exe"
$MsixDir = "..\MsixTemp"
$MsixPath = "..\dist\AnyDownloader.msix"
$CertPath = "..\AnyDownloaderCert.pfx"
$CertPassword = "password123"

if (-not (Test-Path $ExePath)) {
  Write-Host "Error: Executable not found at $ExePath. Run 'flet pack' first." -ForegroundColor Red
  exit 1
}

# 1. Prepare Directory
Write-Host "Preparing MSIX Directory..."
if (Test-Path $MsixDir) { Remove-Item -Recurse -Force $MsixDir }
New-Item -ItemType Directory -Path $MsixDir | Out-Null
New-Item -ItemType Directory -Path "$MsixDir\assets" | Out-Null

Copy-Item $ExePath -Destination $MsixDir

# Ensure all unplated and targetsize MSIX assets are generated
Write-Host "Generating unplated tile and taskbar assets..."
python generate_msix_assets.py

# Copy all application tile & unplated icons for AppxManifest and Jump List
Get-ChildItem -Path "..\assets" | Where-Object { $_.Extension -match "\.(png|ico)$" } | ForEach-Object {
    Copy-Item $_.FullName -Destination "$MsixDir\assets\"
}

# 2. Generate AppxManifest.xml
Write-Host "Generating AppxManifest.xml..."
$Manifest = @"
<?xml version="1.0" encoding="utf-8"?>
<Package
  xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"
  xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10"
  xmlns:rescap="http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities">
  <Identity Name="$IdentityName" ProcessorArchitecture="x64" Publisher="$PublisherName" Version="$Version" />
  <Properties>
    <DisplayName>$DisplayName</DisplayName>
    <PublisherDisplayName>$PublisherDisplayName</PublisherDisplayName>
    <Logo>assets\StoreLogo.png</Logo>
  </Properties>
  <Resources>
    <Resource Language="en-US" />
  </Resources>
  <Dependencies>
    <TargetDeviceFamily Name="Windows.Desktop" MinVersion="10.0.17763.0" MaxVersionTested="10.0.19041.0" />
  </Dependencies>
  <Capabilities>
    <rescap:Capability Name="runFullTrust" />
    <Capability Name="internetClient" />
  </Capabilities>
  <Applications>
    <Application Id="$AppName" Executable="AnyDownloaderApp.exe" EntryPoint="Windows.FullTrustApplication">
      <uap:VisualElements DisplayName="$DisplayName" Description="A modern video and audio downloader" BackgroundColor="transparent" Square150x150Logo="assets\Square150x150Logo.png" Square44x44Logo="assets\Square44x44Logo.png">
        <uap:DefaultTile Wide310x150Logo="assets\Wide310x150Logo.png">
          <uap:ShowNameOnTiles>
            <uap:ShowOn Tile="square150x150Logo" />
          </uap:ShowNameOnTiles>
        </uap:DefaultTile>
      </uap:VisualElements>
    </Application>
  </Applications>
</Package>
"@
$Utf8NoBom = New-Object System.Text.UTF8Encoding $false
[System.IO.File]::WriteAllText((Join-Path (Resolve-Path $MsixDir) "AppxManifest.xml"), $Manifest, $Utf8NoBom)

# 3. Locate Windows SDK Tools
Write-Host "Locating Windows SDK Tools..."
$SdkPath = "C:\Program Files (x86)\Windows Kits\10\bin"
$MakeAppx = Get-ChildItem -Path $SdkPath -Filter "makeappx.exe" -Recurse | Where-Object { $_.DirectoryName -match "x64" } | Select-Object -First 1
$SignTool = Get-ChildItem -Path $SdkPath -Filter "signtool.exe" -Recurse | Where-Object { $_.DirectoryName -match "x64" } | Select-Object -First 1
$MakePri  = Get-ChildItem -Path $SdkPath -Filter "makepri.exe"  -Recurse | Where-Object { $_.DirectoryName -match "x64" } | Select-Object -First 1

if (-not $MakeAppx -or -not $SignTool) {
  Write-Host "Error: MakeAppx.exe or SignTool.exe not found. Please install the Windows 10/11 SDK." -ForegroundColor Red
  exit 1
}

# 3.5 Generate resources.pri index for unplated taskbar & jump list icons
if ($MakePri) {
  Write-Host "Generating resources.pri index with MakePri (unplated taskbar icons)..."
  & $MakePri.FullName createconfig /cf "$MsixDir\priconfig.xml" /dq en-US /pv 10.0.0 /o | Out-Null
  
  # Strip <packaging> element so makepri includes ALL scales (100, 125, 150, 200, 400)
  # directly in resources.pri instead of splitting them into separate resources.scale-*.pri files.
  # In standalone MSIX packages, split PRI files are ignored, causing taskbar icons to show blank.
  $PriConf = Get-Content "$MsixDir\priconfig.xml" -Raw
  $PriConf = $PriConf -replace '<packaging>[\s\S]*?</packaging>', ''
  Set-Content -Path "$MsixDir\priconfig.xml" -Value $PriConf -Encoding UTF8

  # Clean any stale PRI files before generating the new one
  Get-ChildItem -Path $MsixDir -Filter "*.pri" | Remove-Item -Force

  & $MakePri.FullName new /pr $MsixDir /cf "$MsixDir\priconfig.xml" /of "$MsixDir\resources.pri" /o | Out-Null
  if (Test-Path "$MsixDir\priconfig.xml") { Remove-Item "$MsixDir\priconfig.xml" }
} else {
  Write-Host "Warning: makepri.exe not found; packaging without resources.pri" -ForegroundColor Yellow
}

# 4. Create MSIX
Write-Host "Packaging MSIX..."
if (Test-Path $MsixPath) {
  Remove-Item -Force $MsixPath -ErrorAction Stop
}
& $MakeAppx.FullName pack /d $MsixDir /p $MsixPath
if ($LASTEXITCODE -ne 0) {
  Write-Host "Error: MakeAppx.exe failed with exit code $LASTEXITCODE" -ForegroundColor Red
  exit $LASTEXITCODE
}

# 5. Generate Certificate if not exists
if (-not (Test-Path $CertPath)) {
  Write-Host "Generating Self-Signed Certificate..."
  Import-Module Microsoft.PowerShell.Security -ErrorAction SilentlyContinue
  Import-Module PKI -ErrorAction SilentlyContinue
    
  $Cert = New-SelfSignedCertificate -Type Custom -Subject $PublisherName -KeyUsage DigitalSignature -FriendlyName $AppName -CertStoreLocation "Cert:\CurrentUser\My" -TextExtension @("2.5.29.37={text}1.3.6.1.5.5.7.3.3", "2.5.29.19={text}")
  $SecurePassword = ConvertTo-SecureString -String $CertPassword -Force -AsPlainText
  Export-PfxCertificate -Cert "Cert:\CurrentUser\My\$($Cert.Thumbprint)" -FilePath $CertPath -Password $SecurePassword | Out-Null
}

# 6. Sign MSIX
Write-Host "Signing MSIX..."
& $SignTool.FullName sign /fd SHA256 /a /f $CertPath /p $CertPassword $MsixPath
if ($LASTEXITCODE -ne 0) {
  Write-Host "Error: SignTool.exe failed with exit code $LASTEXITCODE" -ForegroundColor Red
  exit $LASTEXITCODE
}

Write-Host "Done! Your MSIX package (v$Version) is ready at: $MsixPath" -ForegroundColor Green
Write-Host "Note: You must install the $CertPath certificate to your 'Trusted Root Certification Authorities' before Windows will let you install the MSIX." -ForegroundColor Yellow
