# AireLink · guía de entrada

Windows x64, interfaz en español. Python 3.13 + PySide6, dos auxiliares .NET 10, FFmpeg externo. Prototipo de duplicación nativa. Mantener separadas las sesiones de pantalla y las URL multimedia. Sin Chrome, AirParrot ni telemetría.

| Tarea | Abrir primero | Función |
|---|---|---|
| Inicio y paquete | main.py, build.ps1 | Instancia única, autoprueba, compilación, dependencias fijadas |
| Interfaz | airelink/ui.py, widgets.py | Window, páginas, eventos, controles, temas y foco |
| Marca | assets/airelink.svg, assets/icons/ | Logo e iconos SVG, color por estado |
| Sesiones | airelink/engine.py | Engine.run, cancelación, PIN, reintentos y señales Qt |
| Orígenes y datos | airelink/model.py | Source, Device, monitores, HWND, DPAPI |
| Detección y reproducción | airelink/receivers.py | pyatv, RAOP, PyChromecast |
| Pantalla | airelink/mirror.py, dxgi.py | FFmpeg, negociación, H.264, Opus, métricas |
| AirPlay Mirroring | native/Program.cs, airelink/worker.py | clr-loader en AireLink.exe, WinPlay.Core, PIN y cuadros por stdin, estado por stdout |
| Cast Streaming | airelink/cast.py | OFFER/ANSWER, RTP, RTCP y retransmisión |
| Vídeo y fotos por AirPlay | airelink/filecast.py, native/FilePlayback.cs | FFmpeg por TCP local, reloj de audio, contrapresión. Sin registrar mensajes de FFmpeg |
| Archivos y QR | airelink/media.py, server.py | Sondas, conversión, WASAPI, rutas temporales |
| Monitor y atajos | display/Program.cs, display/callback.c, airelink/platform_win.py | MttVDD, SwDeviceCreate, UAC, teclas globales |
| Alcance y pruebas | docs/diseno.md, docs/verificacion.md, tests/ | Decisiones y cobertura real |

- Trabajar en la raíz. No indexar .venv, build, dist, bin u obj. No editar copias empaquetadas.
- Ejecutar `.\build.ps1 -SkipPackage` para preparar y `.\.venv\Scripts\python.exe main.py` para abrir. Empaquetar con `.\build.ps1`.
- Probar con `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`. Audio usa WASAPI y el transporte de prueba usa loopback y una ventana propia.
- Hilo Qt para UI. Mandar I/O al bucle de Engine y bloquear solo en ejecutores. Cerrar procesos y sockets en finally. Nunca cambiar de ventana a escritorio de forma implícita.
- Mantener el callback de SwDeviceCreate en la DLL nativa y el reloj UDP en AireLink.exe. No guardar PIN, tokens, direcciones ni contenido en logs. No confundir TCP con latencia visual. No iniciar envíos de prueba a receptores reales ni instalar el controlador sin consentimiento.
- Actualizar este índice y README si cambia el mapa, la compilación o los límites.
