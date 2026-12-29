param([switch]$SkipPackage)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$env:DOTNET_CLI_TELEMETRY_OPTOUT='1'
$env:DOTNET_GENERATE_ASPNET_CERTIFICATE='false'
if (!(Test-Path .venv/Scripts/python.exe)) {
    python -m venv .venv
}
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install --disable-pip-version-check -r requirements.txt
if ($LASTEXITCODE) {throw 'Dependencias de Python'}
New-Item build -ItemType Directory -Force | Out-Null
if (!(Test-Path build/WinPlay/.git)) {
    git clone --no-checkout https://github.com/dineshdhotrad/WinPlay.git build/WinPlay
    git -C build/WinPlay checkout --detach 76c130aa7a61ae19f7d40f763ed2181136b83cc2
}
if ((git -C build/WinPlay rev-parse HEAD) -ne '76c130aa7a61ae19f7d40f763ed2181136b83cc2') {throw 'Revisa la versión de WinPlay.Core'}
if (!(Test-Path build/vdd.zip)) {
    Invoke-WebRequest 'https://github.com/VirtualDrivers/Virtual-Display-Driver/releases/download/26.12.3/VirtualDisplayDriver-x64.Driver.Only.zip' -OutFile build/vdd.zip
}
if ((Get-FileHash build/vdd.zip).Hash -ne '9238068C6288E05445381E7BFB111D71E1A554D44F5F9293D5156D181C83C066') {throw 'Paquete de controlador inesperado'}
$dotnet = if (Test-Path build/sdk/dotnet.exe) {'.\build\sdk\dotnet.exe'} else {'dotnet'}
& $dotnet publish native -c Release -o build/mirror
if ($LASTEXITCODE) {throw 'AirPlay'}
& $python -m ziglang cc -target x86_64-windows-gnu -Os -shared -nostdlib '-Wl,--entry,DllMain' -o build/AireLink.Callback.dll display/callback.c
if ($LASTEXITCODE) {throw 'Callback de pantalla virtual'}
& $dotnet publish display -c Release -o build/display
if ($LASTEXITCODE) {throw 'Pantalla virtual'}
if ($SkipPackage) {return}
& $python -m PyInstaller --noconfirm --windowed --onedir --name AireLink --icon assets/airelink.ico --add-data 'assets:assets' --add-data 'build/mirror:mirror' --add-data 'build/display:display' --collect-submodules pyatv.protocols --collect-submodules zeroconf --hidden-import win32com.shell.shell --exclude-module PySide6.QtNetwork --exclude-module PySide6.QtOpenGL main.py
if ($LASTEXITCODE) {throw 'Empaquetado'}
Copy-Item build/WinPlay/LICENSE dist/AireLink/WinPlay.LICENSE.txt
Copy-Item build/WinPlay/THIRD_PARTY_NOTICES.md dist/AireLink/WinPlay.NOTICES.md
Copy-Item docs/VDD-LICENSE.txt dist/AireLink/
Copy-Item README.md dist/AireLink/
Copy-Item docs dist/AireLink/ -Recurse -Force
New-Item -ItemType Directory -Force dist/AireLink/assets | Out-Null
Copy-Item assets/airelink.svg dist/AireLink/assets/
