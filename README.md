<p align="center"><img src="assets/airelink.svg" width="86" alt="AireLink"></p>
<h1 align="center">AireLink</h1>
<p align="center">
  <img alt="Windows x64" src="https://img.shields.io/badge/Windows-x64-1769fa">
  <img alt="Python 3.13" src="https://img.shields.io/badge/Python-3.13-3672a4">
  <img alt="Qt 6" src="https://img.shields.io/badge/Qt-6-238363">
  <img alt=".NET 10" src="https://img.shields.io/badge/.NET-10-614bd8">
  <img alt="FFmpeg" src="https://img.shields.io/badge/FFmpeg-H.264-2b894b">
  <img alt="Experimental" src="https://img.shields.io/badge/Estado-experimental-d38b19">
</p>

Aplicación de escritorio para duplicar una pantalla o ventana de Windows, enviar audio y reproducir archivos en dispositivos de la red local. Usa sesiones de AirPlay Mirroring y Google Cast Streaming para escritorio. Funciona sin abrir Chrome ni AirParrot.

**Estado experimental.** Se comprobó el descubrimiento de receptores AirPlay, la captura y codificación con GPU, la salida UDP local con control simulado, el audio WASAPI y la conversión. Se confirmó la negociación de imagen y audio con un Apple TV 4K vinculado. Windows creó una pantalla adicional temporal y se probó su captura a 1920 × 1080. Falta validar la presentación en la TV, la reconexión y la latencia de extremo a extremo. No hay garantía de 60 FPS o latencia máxima.

![Interfaz con dos destinos simulados de prueba](docs/interfaz.png)

## Inicio rápido

1. Usa Windows 11 x64 con controladores gráficos actualizados, [.NET Runtime 10 x64](https://dotnet.microsoft.com/download/dotnet/10.0) y [FFmpeg](https://ffmpeg.org/download.html) completo con ffprobe en PATH. Se probó FFmpeg 9.0.2. El paquete incluye el intérprete de Python, Qt y los módulos nativos de AireLink.
2. Abre **dist/AireLink/AireLink.exe**. Conserva la carpeta _internal junto al ejecutable. No necesita permisos de administrador para transmitir a una pantalla existente.
3. Conecta el PC y los receptores a la misma red local IPv4 de confianza. Espera el descubrimiento o pulsa F5. En Diagnóstico puedes ver el perfil de red, estado del firewall y codificador detectado.
4. Elige el origen y marca uno o varios destinos. La imagen del lago es una ilustración. La pantalla empieza a capturarse al transmitir. Si eliges Ventana, el audio del sistema sigue incluyendo las demás aplicaciones.
5. Selecciona perfil y temporizador, pulsa **Transmitir** e introduce el código del televisor si lo pide. Detén el envío antes de cambiar origen, destinos o perfil. Puedes cambiar el temporizador durante el envío.

## Qué se envía

| Origen | Transporte y límites |
|---|---|
| Pantalla o ventana | H.264 mediante AirPlay Mirroring o Cast Streaming. Monitor activo, extendido o virtual. La aplicación se elige mediante su ventana visible. Algunas ventanas aceleradas, minimizadas o protegidas pueden verse negras. |
| Monitor extra | Crea una salida indirecta temporal en Windows y duplica esa salida en el receptor. |
| Audio | Salida WASAPI predeterminada, MP3 para Cast y RAOP cuando lo ofrece AirPlay. Puede introducir búfer. |
| Vídeo | MP4 H.264 4:2:0 con AAC o sin audio hasta 1080p por URL local si cumple los criterios. MKV, MOV, AVI, WebM y otros MP4 se convierten antes de reproducir. |
| Música | MP3 y algunos FLAC directos. AAC, M4A, WAV y los demás se convierten a MP3. |
| Fotos | JPG y PNG directos en Cast. Para AirPlay se convierten en vídeo de 10 segundos. |
| Subtítulos | Guarda un SRT UTF-8 junto al vídeo con el mismo nombre. Se incrusta al convertir. |

La selección directa es conservadora y usa ffprobe. La compatibilidad final depende de cada modelo. Las conversiones necesitan espacio libre para una copia temporal. Los archivos avanzan al finalizar si el receptor informa del fin. Los destinos comparten sesión y calidad común. No hay sincronización precisa entre televisores. Una incompatibilidad puede interrumpir el grupo.

## Monitor extra

Para ver lo mismo en el PC y la tele, elige **Pantalla**, marca el televisor y pulsa **Transmitir**. Para tener dos escritorios independientes haz lo siguiente.

1. Marca tu televisor en **Destinos** y pulsa **Monitor extra**. Acepta la confirmación de extensión y el permiso que solicita Windows. El auxiliar comprueba el paquete firmado [MttVDD 26.12.3](https://github.com/VirtualDrivers/Virtual-Display-Driver/releases/tag/26.12.3) y crea una salida de vídeo temporal.
2. AireLink selecciona exclusivamente la pantalla nueva del controlador virtual e inicia el envío. Si la TV muestra solo el fondo del escritorio, selecciona una ventana en el PC y pulsa **Win + Mayús + →** para pasarla al monitor de al lado. Repite si hay varios monitores. También puedes arrastrar la ventana.
3. Para ordenar las pantallas abre Configuración de Windows → Sistema → Pantalla → Identificar. El monitor adicional debe estar en modo Extender.
4. **Detener** finaliza la sesión y desconecta el monitor temporal. El controlador queda disponible para el próximo uso. Al repetir este envío se vuelve a crear el monitor.

## Perfiles, controles y privacidad

- Todos los perfiles solicitan 60 FPS (30 solo en los reintentos). Cine usa más búfer en Cast. Las pantallas se capturan con DXGI (ddagrab) y, si falla, con GDI. Automático elige por tipo de archivo y palabras del título de la ventana. Límite configurable de 720p a 2160p. Las dimensiones reales se negocian. Al fallar, hasta dos reintentos con 720p30 y, al final, codificación por CPU.
- El panel mide FPS de salida del proceso, cuadros descartados por FFmpeg, reenvíos Cast y tiempo de conexión TCP al primer destino. El tiempo TCP excluye captura, decodificación y búfer. Para medir latencia visual, filma un contador de milisegundos simultáneamente en ambas pantallas y compara varios cuadros.
- El ajuste de audio se aplica a Cast en directo, a conversiones de vídeo y a archivos por AirPlay. Un valor positivo retrasa el audio. La duplicación por AirPlay gestiona su propio reloj.
- Vídeos y fotos por AirPlay usan el canal de duplicación: un solo receptor, sin mezclar con Cast, sin pausa ni salto. Se envía siempre el audio del archivo (nunca el del PC). Admite un `.srt` con el mismo nombre. Primera pista de vídeo y de audio.
- En Ajustes activa el QR antes de conectar. Durante la sesión abre el icono QR. Permite avanzar y detener desde el teléfono. Cualquier persona con el enlace puede controlarla. Se revoca al cerrar o reconectar. Usa HTTP en una red de confianza. Evita mostrar el QR a espectadores sin permiso.
- Modo privado desactiva QR, avisos de sesión y guardado de nuevos vínculos y del último envío. Puede usar credenciales previas. No oculta información visible en el escritorio ni silencia otras aplicaciones. La cola vive en memoria.
- Preferencias, credenciales y último envío en %LOCALAPPDATA%\AireLink con DPAPI del usuario de Windows. El PIN se usa para emparejar. Las credenciales de multimedia y duplicación son independientes. **Olvidar vínculos e historial** elimina ambas. No hay analítica ni telemetría de AireLink. No uses receptores o redes desconocidos.
- Mini controlador y menú de bandeja para detener o avanzar. La flecha superior oculta la ventana en la bandeja. Cerrar la ventana principal termina la sesión y sale.

| Tecla | Acción |
|---|---|
| Ctrl + Alt + F12 | Detener de inmediato, global y configurable |
| Ctrl + Alt + F9 | Repetir último envío guardado, global y configurable |
| Ctrl + 1…4 | Transmitir, cola, diagnóstico y ajustes |
| Ctrl + O / Ctrl + Intro | Añadir archivos / iniciar o detener |
| F5 / Tab / Espacio | Actualizar destinos / recorrer controles / activar selección |

## Diagnóstico

- **No aparecen receptores**. Verifica Wi-Fi o Ethernet, la misma subred, multicast mDNS UDP 5353 y aislamiento de clientes. Google Cast y AirPlay deben estar activos en el destino.
- **Detectado pero no reproduce**. Comprueba la autorización de AireLink para redes privadas y el puerto TCP efímero si usas archivos o QR. Cast Streaming también requiere UDP. No desactives el firewall.
- **Tiempo de espera de sincronización tras vincular**. El código ya fue aceptado. El televisor necesita comunicarse por UDP con AireLink. Comprueba los permisos en la red de confianza y la conexión del televisor antes de volver a intentar. Conserva el vínculo.
- **Falla el PIN**. Habilita acceso por código en el Apple TV y olvida el vínculo local antes de repetir. El auxiliar AirPlay se orienta a equipos compatibles con emparejamiento HAP, no cubre todos los televisores antiguos.
- **Hay retraso o cortes**. Prueba con un destino, Ethernet o 5 GHz y 720p. Si la codificación falla revisa FFmpeg y los controladores de vídeo.
- **No hay audio**. Activa una salida de sonido en Windows antes de enviar y revisa Audio del sistema. Algunos receptores aceptan solo vídeo.

## Desarrollo y arquitectura

Requiere Git, Python 3.13 x64 con pip, SDK .NET 10 x64, PowerShell y acceso a PyPI, GitHub y NuGet durante la compilación.

```powershell
.\build.ps1
.\.venv\Scripts\python.exe main.py
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

El script crea .venv, restaura versiones fijadas en requirements.txt, descarga WinPlay en un commit fijo y verifica el SHA-256 del controlador. Compila el callback nativo de Windows mediante Zig y los dos módulos C# y empaqueta con PyInstaller en dist/AireLink. Usa -SkipPackage para desarrollo. Las pruebas de audio necesitan una salida WASAPI y procesan audio local sin guardarlo. Con la aplicación cerrada, el argumento --self-test ejecuta detección y escribe un resumen local self-test.txt.

| Ruta | Responsabilidad |
|---|---|
| main.py, airelink/ui.py, widgets.py | Entrada Qt, navegación, cola, temas, controles y bandeja |
| airelink/engine.py, model.py | Bucle asyncio en otro hilo, estados, validación, persistencia y cancelación |
| airelink/receivers.py | Descubrimiento mDNS y reproducción con pyatv y PyChromecast |
| airelink/mirror.py, dxgi.py, cast.py | Captura, negociación, fragmentación, RTP/RTCP y transporte de duplicación |
| native/ | Biblioteca .NET de AirPlay Mirroring cargada en otra instancia de AireLink, WinPlay.Core, H.264 y audio del sistema |
| display/, airelink/platform_win.py | Monitor temporal, permisos y atajos de Windows |
| airelink/media.py, server.py | FFmpeg, audio WASAPI, HTTP de sesión, rangos y mando QR |
| assets/, docs/, tests/ | Logo SVG, iconos, diseño, referencias y pruebas |

Consulta [las decisiones de diseño](docs/diseno.md) y [las pruebas y límites](docs/verificacion.md). La aplicación usa [WinPlay.Core](https://github.com/dineshdhotrad/WinPlay/tree/76c130aa7a61ae19f7d40f763ed2181136b83cc2) bajo GPL-3.0-or-later en el auxiliar de duplicación. El paquete conserva sus avisos y los de [Virtual Display Driver](docs/VDD-LICENSE.txt). Para redistribuir revisa las obligaciones de cada dependencia y entrega el código fuente correspondiente. FFmpeg se usa como ejecutable externo.
