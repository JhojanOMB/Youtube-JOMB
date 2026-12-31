# =============================================================================
# create_selfsigned_cert.ps1 - Crea un certificado autofirmado para Code Signing
# SOLO para pruebas. Para producción, compra un certificado real (DigiCert, Sectigo, etc.)
# =============================================================================

param(
    [Parameter(Mandatory=$false)]
    [string]$OutputFile = "$PSScriptRoot\code_sign_cert.pfx",

    [Parameter(Mandatory=$false)]
    [string]$Password = "JombCodeSign2026",

    [Parameter(Mandatory=$false)]
    [string]$Subject = "CN=JOMB S.A.S, O=Youtube-JOMB, C=MX"
)

$ErrorActionPreference = "Stop"

Write-Host "Creando certificado autofirmado para Code Signing..." -ForegroundColor Cyan

# Crear certificado autofirmado en el almacén personal
$cert = New-SelfSignedCertificate `
    -Subject $Subject `
    -KeyExportPolicy Exportable `
    -KeySpec Signature `
    -KeyLength 2048 `
    -KeyAlgorithm RSA `
    -HashAlgorithm SHA256 `
    -CertStoreLocation "Cert:\CurrentUser\My" `
    -NotAfter (Get-Date).AddYears(5) `
    -TextExtension @("2.5.29.37={text}1.3.6.1.5.5.7.3.3", "2.5.29.19={text}")

if (-not $cert) {
    Write-Error "No se pudo crear el certificado."
    exit 1
}

Write-Host "Certificado creado en el almacén: $($cert.Thumbprint)" -ForegroundColor Green

# Exportar a PFX
$certPath = "Cert:\CurrentUser\My\$($cert.Thumbprint)"
Export-PfxCertificate -Cert $certPath -FilePath $OutputFile -Password (ConvertTo-SecureString -String $Password -Force -AsPlainText)

if (Test-Path $OutputFile) {
    Write-Host "Certificado exportado a: $OutputFile" -ForegroundColor Green
    Write-Host "Contraseña: $Password" -ForegroundColor Yellow
    Write-Host "`nIMPORTANTE: Para producción, adquiere un certificado de Code Signing real." -ForegroundColor Red
    Write-Host "Un certificado autofirmado no eliminará las advertencias de SmartScreen." -ForegroundColor Yellow
} else {
    Write-Error "No se pudo exportar el certificado."
    exit 1
}
