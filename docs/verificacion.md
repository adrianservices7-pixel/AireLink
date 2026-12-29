# Comprobaciones de AireLink

Versión experimental para Windows x64. Entorno de desarrollo con Python 3.13, Qt 6.12, SDK .NET 10, FFmpeg 9.0.2, Intel Iris Xe y NVIDIA RTX 3050 Laptop. El controlador ya estaba instalado por el usuario. Las pruebas de conexión no transmitieron contenido a los televisores.

## Verificado localmente

- Compilación de los dos proyectos .NET, arranque del paquete PyInstaller y detección de cuatro receptores AirPlay. No apareció ningún equipo Google Cast durante la exploración. Autoprueba con Wi-Fi, perfil público y firewall activo.
- Se comprobó la firma del catálogo de MttVDD y el hash del ZIP de publicación. El programa solicita elevación solo al pulsar Monitor extra y confirmar la acción.
- Ventanas Qt en tema grafito y claro a 1184 × 752, 800 × 660 y 640 × 600. El diseño compacto apila tarjetas con desplazamiento vertical.
- Dieciocho pruebas automáticas. También cubren el tiempo de espera de AirPlay, el proceso de sincronización, la identificación del adaptador virtual, los errores de Windows y el inicio, parada y cancelación de la extensión. Selección de perfil y dimensiones, origen inválido, DPAPI, fragmentación y reenvío Cast, rangos y permisos HTTP, autorización de mando, conversión MKV con SRT, entrada de vídeo sintética, WASAPI con MP3, WASAPI con Opus y captura de prueba a UDP local.
- La última prueba crea una ventana estática propia de 1920 × 1080. Usa captura real por HWND, FFmpeg, fragmentación, cifrado, datagramas UDP y retroalimentación local. Simula la negociación y los acuses del receptor. No decodifica en un televisor. Las primeras ejecuciones midieron de 46 a 58 FPS en intervalos de aproximadamente un segundo. El rendimiento varía con el contenido, el monitor, la GPU y la carga. La ráfaga inicial del generador sintético no mide FPS sostenidos.

## Corrección de AirPlay y Monitor extra

- Antes del cambio, el Apple TV 4K verificó el vínculo existente y la sesión inicial, pero el segundo SETUP agotó el tiempo de espera tanto con audio como sin él. Solo la aplicación principal tenía permiso UDP entrante. El trabajador ahora carga la biblioteca .NET en una instancia de AireLink. La comprobación del paquete con el mismo vínculo alcanzó READY con audio negociado. No se borró el vínculo ni se cambiaron las reglas del firewall.
- Windows tenía el paquete MttVDD pero SwDeviceCreate devolvía 0x8007007E. Al usar el callback de una DLL nativa se enumeró un tercer monitor. Se comprobó el cambio temporal de 800 × 600 a 1920 × 1080 a 60 Hz, la captura local con NVENC y la retirada al salir. El refresco solicitado al monitor y los FPS presentados en TV son mediciones diferentes.

## Pruebas de aceptación pendientes

| Escenario | Procedimiento | Evidencia necesaria |
|---|---|---|
| Apple TV con PIN | Transmitir un patrón sin datos personales. Introducir PIN, detener y repetir. Olvidar y emparejar de nuevo | Imagen, audio, reutilización autorizada, rechazo del código erróneo y cierre |
| Chromecast o TV Cast | Seleccionar pantalla, ventana y audio por separado | Negociación, recepción H.264 y Opus, estabilidad, parada en la TV |
| Rendimiento | Probar 1080p con movimiento, perfil Juego, Ethernet y Wi-Fi durante 15 min | FPS sostenidos, pérdidas, CPU, GPU y latencia visual mediana y percentil 95 con cámara externa |
| Monitor extra | Aceptar UAC en un entorno de prueba, comprobar en Configuración, mover una ventana, transmitir y desconectar | Pantalla adicional independiente. Verificar retirada al salir y persistencia del paquete |
| Fallos | Apagar TV, cortar temporalmente red, cerrar ventana, detener durante PIN y conversión | Recuperación limitada, mensajes accionables y ausencia de captura residual |
| Multimedia | Probar cada formato en cada modelo, SRT, cola, QR en otro equipo y múltiples destinos | Inicio, duración, avance, compatibilidad directa o conversión, revocación del mando |

No se considera validada la baja latencia extremo a extremo hasta completar estas pruebas.
