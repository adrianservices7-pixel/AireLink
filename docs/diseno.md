# AireLink · decisiones previas a la implementación

## Experiencia
Una ventana de escritorio, navegación lateral compactable y vista principal con estado, origen, destinos y barra de envío. Un único botón azul inicia. Mientras se transmite se convierte en detener. Sin dispositivos ficticios. La ilustración del origen evita mostrar información del escritorio en reposo. El selector identifica el nombre y las dimensiones del origen sin capturarlo.

| Momento | Interacción | Respuesta y recuperación |
|---|---|---|
| Inicio | Elegir pantalla, ventana, archivo o audio | Detectar en segundo plano, mostrar búsqueda, resultados con protocolo o ayuda de red y reintento |
| Conexión | Marcar receptores, escoger perfil y transmitir | Validar fuente y ruta LAN, pedir PIN si AirPlay lo requiere, ofrecer olvido y nueva vinculación. Nunca guardar PIN literal |
| Envío diario | Repetir con atajo o bandeja | Validar identificadores y existencia del origen, rechazar ventanas cerradas, sin elegir otro destino |
| Directo | Capturar monitor o HWND y salida WASAPI opcional | GPU cuando pase prueba, descenso de calidad y reconexión limitada. No cambiar a escritorio si desaparece una ventana |
| Biblioteca | Añadir archivos a cola, SRT del mismo nombre | Envío conservador según códecs, conversión si hace falta. Siguiente manual o al terminar, fotos con duración limitada en cola |
| Sesión | Temporizador, QR opcional, mini controlador, estadísticas, siguiente, pánico | Bloquear origen y perfil durante envío, detener para cambiar. Cancelación revoca URLs y detiene captura. Diferenciar tiempo de red de latencia visual |
| Privacidad | Activar antes de enviar | Sin QR, historial ni credenciales nuevas, notificaciones discretas. Sigue compartiéndose el contenido seleccionado |
| Extensión | Elegir salida secundaria o Monitor extra | Crear salida temporal con MttVDD mediante consentimiento UAC y elegirla en AireLink |
| Fallo | Indicar si faltan red, receptor, permisos, códec o audio | Diagnóstico local y guía sin cambiar firewall. Estados recuperables y parada explícita |

## Sistema visual
Grafito con superficies elevadas, tipografía Segoe UI, acento azul eléctrico para selección y acción, verde activo, ámbar recuperación, rojo error. Alternativa clara. Retícula de 8, iconos SVG de 20–24, objetivos de 40–48, focos visibles, nombres accesibles, tabulador y atajos. Reorganizar paneles en ventanas estrechas, scroll vertical y escalado de Qt. Transición breve de página y actividad visible durante tareas asíncronas.

## Comparación técnica
| Alternativa | Fortalezas | Coste para este caso |
|---|---|---|
| C++/WinUI, Windows Graphics Capture y Media Foundation | Acceso directo a D3D y baja latencia de captura | Implementación y mantenimiento de protocolos, negociación y empaquetado |
| C# / WPF | Integración de Windows, buena interfaz nativa | Puente para pyatv o duplicar su trabajo. No hay SDK .NET instalado en el equipo inicial |
| Rust / Tauri | Ejecutable base pequeño, WebView2 | Puente de procesos, más piezas para integrar AirPlay y RAOP |
| Python / Qt Widgets, FFmpeg nativo | pyatv, PyChromecast, interfaz sin navegador y trabajo pesado fuera del intérprete | Mayor distribución y memoria base, copias de GDI fuera de la ruta DXGI |

Elegimos Qt, FFmpeg y bibliotecas de protocolo, con dos auxiliares .NET compilados en el proyecto. El hilo Qt controla la interfaz. Un bucle asyncio gestiona red y reproducción. Las operaciones bloqueantes se ejecutan fuera del hilo gráfico.

## Revisión tras precisar el requisito de tiempo real

El primer diseño planteaba HLS y dependía de una pantalla existente. Se retiró HLS. La duplicación necesita sesiones específicas AirPlay Mirroring y Cast Streaming. El envío de archivos por URL se mantiene separado. No se requieren Chrome, AirParrot ni Miracast.

- Capturar por DXGI Desktop Duplication cuando coinciden monitor NVIDIA y tamaño NVENC. Para otros monitores y ventanas usar GDI por coordenadas físicas o HWND. Vídeo Annex B con delimitadores AUD, sin cuadros B. Un solo codificador alimenta los destinos. Conservar la relación de aspecto y ajustar al límite común.
- AirPlay usa un módulo C# con WinPlay.Core para emparejar y enviar. Google Cast usa PyChromecast para el canal de control y el código de transporte local para negociar H.264 y Opus, enviar RTP y recibir RTCP. Los avisos “Transmitiendo” se basan en cuadros enviados para AirPlay y retorno RTCP para Cast. No acreditan que el televisor haya presentado cada cuadro.
- Los intentos de recuperación reducen calidad y finalmente usan CPU. Un cierre voluntario cancela todas las tareas. La interfaz registra tiempo de red TCP por separado. El objetivo de 60 FPS no garantiza respuesta interactiva.
- Monitor extra mediante dispositivo software de Windows con controlador de pantalla indirecta. La concesión de permisos se solicita solo al utilizar esta función. Windows conserva el controlador y retira el dispositivo al cerrarse el auxiliar.

## Referencias
- [Qt Widgets](https://doc.qt.io/qtforpython-6/PySide6/QtWidgets/) y [FFmpeg gdigrab](https://ffmpeg.org/ffmpeg-devices.html#gdigrab)
- [Cast y formatos por receptor](https://developers.google.com/cast/docs/media) y [PyChromecast](https://github.com/home-assistant-libs/pychromecast)
- [Matriz de pyatv](https://pyatv.dev/documentation/supported_features/). AirPlay por URL y RAOP tienen capacidades distintas. La duplicación utiliza [WinPlay.Core](https://github.com/dineshdhotrad/WinPlay) por separado.
- [IddCx](https://learn.microsoft.com/windows-hardware/drivers/display/indirect-display-driver-model-overview) y [DPAPI](https://learn.microsoft.com/windows/win32/seccrypto/example-c-program-using-cryptprotectdata)
- [Protocolo Cast Streaming](https://github.com/chromium/openscreen/blob/main/cast/protocol/streaming_session_protocol.md) y [limitaciones del emisor independiente de Open Screen en Windows](https://chromium.googlesource.com/openscreen/+/HEAD/cast/docs/USING.md).
- [Virtual Display Driver](https://github.com/VirtualDrivers/Virtual-Display-Driver/releases/tag/26.12.3) y [SwDeviceCreate](https://learn.microsoft.com/windows/win32/api/swdevice/nf-swdevice-swdevicecreate).
