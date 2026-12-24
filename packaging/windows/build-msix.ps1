# Empaquetado MSIX para Microsoft Store — Donexto
# Uso: .\build-msix.ps1 -PublisherId "CN=XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX" -PackageVersion "1.0.0.0"
param(
  [Parameter(Mandatory=$true)][string]$PublisherId,
  [string]$PackageVersion = "1.0.0.0",
  [string]$AppUrl = "https://app.donexto.com",
  [string]$OutDir = ".\out"
)

$ErrorActionPreference = "Stop"
if ($PublisherId -notmatch "^CN=") { throw "PublisherId debe iniciar con CN= (obtenido en Microsoft Partner Center)." }

$Stage = Join-Path $OutDir "stage"
$Assets = Join-Path $Stage "Assets"
New-Item -ItemType Directory -Force -Path $Assets | Out-Null

$Template = Get-Content -Raw -Path (Join-Path $PSScriptRoot "AppxManifest.template.xml")
$Manifest = $Template.Replace("${PUBLISHER_ID}", $PublisherId).Replace("${PACKAGE_VERSION}", $PackageVersion).Replace("${APP_URL}", $AppUrl)
Set-Content -Path (Join-Path $Stage "AppxManifest.xml") -Value $Manifest -Encoding UTF8

$IconSrc = Join-Path $PSScriptRoot "..\..\frontend\public\icons\icon-512.png"
if (Test-Path $IconSrc) {
  foreach ($name in @("StoreLogo.png","Square150x150Logo.png","Square44x44Logo.png","Wide310x150Logo.png","SplashScreen.png")) {
    Copy-Item -Path $IconSrc -Destination (Join-Path $Assets $name) -Force
  }
}

$MsixPath = Join-Path $OutDir "Donexto_$PackageVersion.msix"
if (Get-Command makeappx.exe -ErrorAction SilentlyContinue) {
  & makeappx.exe pack /d $Stage /p $MsixPath /o
  Write-Host "MSIX generado en $MsixPath"
} else {
  Write-Host "Manifiesto preparado en $Stage. Instala Windows 11 SDK (makeappx.exe) o sube el paquete con PWABuilder."
}
