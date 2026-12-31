# 🔐 Firma Digital de Youtube-JOMB

Para que Windows SmartScreen **no marque la aplicación como insegura**, es necesario firmar el ejecutable (`.exe`) y el instalador con un certificado de **Code Signing**.

## ¿Qué necesitas?

1. **Certificado de Code Signing** (de una CA reconocida: DigiCert, Sectigo, GlobalSign, etc.)
   - Archivo `.pfx` con la clave privada
   - Contraseña del certificado
   - **Costo:** anual, aproximadamente $100–$400 USD/año

2. **Windows SDK** (incluye `signtool.exe`)
   - Se instala con Visual Studio o por separado: [Windows SDK](https://developer.microsoft.com/windows/downloads/windows-sdk/)

---

## Archivos creados/modificados

| Archivo | Descripción |
|---------|-------------|
| `create_selfsigned_cert.ps1` | Crea un certificado autofirmado para **pruebas locales** |
| `sign_code.ps1` | Firma el `.exe` y el instalador con `signtool` |
| `installer_script.iss` | Configuración de Inno Setup con `SignTool` para firmar el instalador al compilar |
| `youtube.spec` | Incluye `light.qss` en el build de PyInstaller |

---

## Paso 1: Crear certificado (solo pruebas)

```powershell
.\create_selfsigned_cert.ps1
```

Esto genera `code_sign_cert.pfx` con contraseña `JombCodeSign2026`.

> ⚠️ **Importante:** Un certificado autofirmado **no eliminará** las advertencias de SmartScreen. Es solo para pruebas. Para producción, compra un certificado real.

---

## Paso 2: Compilar la aplicación (PyInstaller)

```powershell
pyinstaller youtube.spec --noconfirm
```

Esto genera `dist\Youtube-JOMB.exe`.

---

## Paso 3: Firmar el ejecutable

```powershell
.\sign_code.ps1 -CertFile "code_sign_cert.pfx" -CertPassword "JombCodeSign2026"
```

Esto firma `dist\Youtube-JOMB.exe` con timestamp de DigiCert.

---

## Paso 4: Compilar e firmar el instalador (Inno Setup)

1. Instala [Inno Setup](https://jrsoftware.org/isinfo.php)
2. Abre `installer_script.iss` en Inno Setup Compiler
3. Compila → genera `installer\Youtube-JOMB_0.0.0.exe`
4. El script ya incluye la directiva `SignTool` para firmar automáticamente

O firma manualmente después de compilar:
```powershell
.\sign_code.ps1 -InstallerPath "installer\Youtube-JOMB_0.0.0.exe" -SkipInstaller
```

---

## Paso 5: Verificar la firma

```powershell
signtool verify /pa /v "dist\Youtube-JOMB.exe"
signtool verify /pa /v "installer\Youtube-JOMB_0.0.0.exe"
```

---

## Notas importantes

- **SmartScreen:** Incluso con firma, SmartScreen puede mostrar advertencia la primera vez si el certificado no tiene reputación. Con un certificado de CA real y uso continuo, la reputación se construye y las advertencias desaparecen.
- **Timestamp:** El servidor de timestamp (`http://timestamp.digicert.com`) asegura que la firma siga siendo válida después de que el certificado expire.
- **Certificado real:** Para producción, adquiere un certificado EV Code Signing (mayor confianza, SmartScreen confía más rápido).
