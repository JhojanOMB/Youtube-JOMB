# =============================================================================
# sign_code.ps1 - Firma digital de Youtube-JOMB (exe + instalador)
# Requiere: Windows SDK (signtool.exe) y un certificado de Code Signing (.pfx)
# =============================================================================

param(
    [Parameter(Mandatory=$false)]
    [string]$CertFile = "$PSScriptRoot\code_sign_cert.pfx",

    [Parameter(Mandatory=$false)]
    [string]$CertPassword = "",

    [Parameter(Mandatory=$false)]
    [string]$TimeStampServer = "http://timestamp.digicert.com",

    [Parameter(Mandatory=$false)]
    [string]$ExePath = "$PSScriptRoot\dist\Youtube-JOMB.exe",

    [Parameter(Mandatory=$false)]
    [string]$InstallerPath = "$PSScriptRoot\installer\Youtube-JOMB_*.exe",

    [switch]$SkipInstaller
)

$ErrorActionPreference = "Stop"

# --- Buscar signtool.exe en el Windows SDK ---
function Find-SignTool {
    $candidates = @(
        "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe",
        "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x86\signtool.exe",
        "${env:ProgramFiles}\Windows Kits\10\bin\*\x64\signtool.exe",
        "C:\Program Files (x86)\Windows Kits\10\bin\*\x64\signtool.exe"
    )
    foreach ($pat in $candidates) {
        $found = Get-ChildItem -Path $pat -ErrorAction SilentlyContinue | Select-Object -Last 1
        if ($found) {
            return $found.FullName
        }
    }
    return $null
}

$signtool = Find-SignTool
if (-not $signtool) {
    Write-Error "No se encontró signtool.exe. Instala el Windows SDK (Windows Kits)."
    exit 1
}
Write-Host "Usando signtool: $signtool" -ForegroundColor Cyan

# --- Validar certificado ---
if (-not (Test-Path $CertFile)) {
    Write-Error "No se encontró el archivo de certificado: $CertFile"
    Write-Host "Genera uno con: .\create_selfsigned_cert.ps1" -ForegroundColor Yellow
    exit 1
}

# --- Firma el ejecutable ---
if (Test-Path $ExePath) {
    Write-Host "Firmando ejecutable: $ExePath" -ForegroundColor Cyan
    $args = @(
        "sign", "/a",
        "/f", $CertFile,
        "/p", $CertPassword,
        "/t", $TimeStampServer,
        "/fd", "SHA256",
        "/tr", $TimeStampServer,
        "/td", "SHA256",
        $ExePath
    )
    & $signtool @args
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Error firmando el ejecutable."
        exit 1
    }
    Write-Host "Ejecutable firmado correctamente." -ForegroundColor Green
} else {
    Write-Warning "No se encontró el ejecutable: $ExePath (se omite)"
}

# --- Firma el instalador ---
if (-not $SkipInstaller) {
    $installerFiles = Get-Item -Path $InstallerPath -ErrorAction SilentlyContinue
    if ($installerFiles) {
        foreach $inst in $installerFiles {
            Write-Host "Firmando instalador: $($inst.FullName)" -ForegroundColor Cyan
            $args = @(
                "sign", "/a",
                "/f", $CertFile,
                "/p", $CertPassword,
                "/t", $TimeStampServer,
                "/fd", "SHA256",
                "/tr", $TimeStampServer,
                "/td", "SHA256",
                $inst.FullName
            )
            & $signtool @args
            if ($LASTEXITCODE -ne 0) {
                Write-Error "Error firmando el instalador."
                exit 1
            }
            Write-Host "Instalador firmado correctamente." -ForegroundColor Green
        }
    } else {
        Write-Warning "No se encontró el instalador: $InstallerPath (se omite)"
    }
}

Write-Host "`nFirmado completado." -ForegroundColor Green
