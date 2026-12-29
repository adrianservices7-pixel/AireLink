import asyncio
import copy
import time
from contextlib import suppress
from dataclasses import replace

import pyatv
import pychromecast
from pyatv import exceptions
from pyatv.const import PairingRequirement, Protocol
from pyatv.protocols.airplay.utils import AirPlayFlags, parse_features
from pychromecast.discovery import CastBrowser, SimpleCastListener, create_zeroconf
from pychromecast.error import PyChromecastError
from pychromecast.models import HostServiceInfo

from .model import Device, read_data, save_data


def scan_cast():
    browser = CastBrowser(SimpleCastListener(), create_zeroconf())
    browser.start_discovery()
    try:
        time.sleep(4)
        devices = []
        for info in browser.devices.copy().values():
            if not info.host:
                continue
            cfg = replace(info, services={HostServiceInfo(info.host, info.port)})
            devices.append(
                Device(
                    "cast:" + str(info.uuid),
                    info.friendly_name or info.host,
                    info.host,
                    "Google Cast",
                    cfg,
                    info.cast_type in ("audio", "group"),
                )
            )
        return devices
    finally:
        browser.stop_discovery()


def audio_only(cfg):
    service = cfg.get_service(Protocol.AirPlay)
    if not service:
        return True
    raw = service.properties.get("features")
    if not raw:
        return False
    try:
        flags = parse_features(raw)
        return not bool(
            flags
            & (
                AirPlayFlags.SupportsAirPlayScreen
                | AirPlayFlags.SupportsAirPlayVideoV1
                | AirPlayFlags.SupportsAirPlayVideoV2
            )
        )
    except (ValueError, TypeError):
        return False


async def scan_apple():
    configs = await pyatv.scan(
        asyncio.get_running_loop(),
        timeout=4,
        protocol={Protocol.AirPlay, Protocol.RAOP},
    )
    return [
        Device(
            "apple:" + str(c.identifier),
            c.name,
            str(c.address),
            "AirPlay",
            c,
            audio_only(c),
        )
        for c in configs
        if c.identifier
    ]


async def discover():
    results = await asyncio.gather(
        asyncio.to_thread(scan_cast), scan_apple(), return_exceptions=True
    )
    return [d for group in results if isinstance(group, list) for d in group], [
        type(r).__name__ for r in results if isinstance(r, Exception)
    ]


AUTH_ERRORS = (
    exceptions.AuthenticationError,
    exceptions.InvalidCredentialsError,
    exceptions.PairingError,
)


def mirror_credentials(device_key):
    """The screen-mirroring pairing (WinPlay.Core) in pyatv's format, or None."""
    entry = (read_data("mirror.dat") or {}).get(
        device_key.replace(":", "").replace("-", "").upper()
    )
    if not entry:
        return None
    fields = ("ReceiverPublicKey", "OurPrivateKey", "ReceiverId", "OurId")
    if not all(entry.get(name) for name in fields):
        return None
    return ":".join(entry[name].lower() for name in fields)


async def apple_config(device, audio, ask, private, force=False):
    cfg = copy.deepcopy(device.info)
    proto = (
        Protocol.RAOP if audio and cfg.get_service(Protocol.RAOP) else Protocol.AirPlay
    )
    svc = cfg.get_service(proto)
    if not svc:
        raise ValueError("Este receptor solo admite audio.")
    for service in cfg.services:
        service.enabled = service.protocol == proto
    key = device.key + proto.name
    saved = read_data("pairs", {})
    # RAOP (audio) keeps its own pairing.
    shared = None
    if proto == Protocol.AirPlay and not force:
        shared = mirror_credentials(device.key)
    if shared:
        svc.credentials = shared
    elif key in saved and not force:
        svc.credentials = saved[key]
    elif force or svc.pairing == PairingRequirement.Mandatory:
        handler = await pyatv.pair(cfg, proto, asyncio.get_running_loop())
        try:
            await handler.begin()
            pin = await ask(device.name)
            if not pin:
                raise ValueError("Vinculación cancelada.")
            handler.pin(pin)
            try:
                await handler.finish()
            except AUTH_ERRORS as exc:
                raise ValueError(
                    "La TV rechazó la vinculación. Para vídeos, vincula primero "
                    "duplicando la pantalla y vuelve a enviar el archivo."
                ) from exc
            if not handler.has_paired:
                raise ValueError("No se pudo verificar el PIN.")
            svc.credentials = handler.service.credentials
            if not private:
                saved = read_data("pairs", {})
                saved[key] = svc.credentials
                save_data("pairs", saved)
        finally:
            await handler.close()
    return cfg, proto


async def _apple_play(d, config, portal, ready):
    cfg, proto = config
    atv = await asyncio.wait_for(pyatv.connect(cfg, asyncio.get_running_loop()), 12)
    try:
        if proto == Protocol.RAOP:
            source = str(portal.path) if portal.path else portal.url
            portal.hosts.add(portal.ip)
            playing = asyncio.create_task(atv.stream.stream_file(source))
        else:
            playing = asyncio.create_task(atv.stream.play_url(portal.url))
        try:
            for _ in range(100):
                await asyncio.sleep(0.2)
                if playing.done():
                    await playing
                    if proto != Protocol.RAOP and d.host not in portal.opened:
                        raise RuntimeError(
                            "El receptor no abrió el archivo. Comprueba AirPlay y el firewall."
                        )
                    return
                if (
                    d.host in portal.opened
                    or proto == Protocol.RAOP
                    and (portal.path or portal.clients)
                ):
                    ready.set()
                    await playing
                    return
            raise RuntimeError(
                "AirPlay no recibió datos. Comprueba las reglas de red privada."
            )
        finally:
            playing.cancel()
            await asyncio.gather(playing, return_exceptions=True)
    finally:
        tasks = atv.close()
        if tasks:
            await asyncio.wait(tasks, timeout=2)


async def apple_send(d, config, portal, ready):
    try:
        await _apple_play(d, config, portal, ready)
    except AUTH_ERRORS as exc:
        raise ValueError(
            f"El receptor rechazó la reproducción del archivo. "
            f"Detalle: {type(exc).__name__}: {exc}"
        ) from exc


async def cast_send(d, portal, ready):
    cc = await asyncio.to_thread(
        pychromecast.get_chromecast_from_cast_info,
        d.info,
        None,
        tries=2,
        timeout=4,
        retry_wait=1,
    )
    mc = cc.media_controller
    try:
        await asyncio.to_thread(cc.wait, 10)
        await asyncio.to_thread(
            mc.play_media,
            portal.url,
            portal.mime,
            title="AireLink",
            stream_type="BUFFERED" if portal.path else "LIVE",
        )
        start = time.monotonic()
        while True:
            await asyncio.sleep(0.4)
            status = mc.status
            if status.content_id == portal.url:
                if status.player_state in ("PLAYING", "PAUSED"):
                    ready.set()
                if status.idle_reason == "FINISHED":
                    return
                if status.idle_reason in ("ERROR", "CANCELLED", "INTERRUPTED"):
                    raise RuntimeError("Google Cast interrumpió el contenido.")
            elif ready.is_set() and status.content_id:
                raise ValueError("Otra aplicación tomó el control del televisor.")
            if ready.is_set() and status.player_state == "IDLE":
                return
            if not ready.is_set() and time.monotonic() - start > 22:
                raise RuntimeError(
                    "Cast no inició la reproducción. Revisa formato, red privada y firewall."
                )
    finally:
        if mc.status.content_id == portal.url:
            with suppress(PyChromecastError, OSError, RuntimeError):
                await asyncio.to_thread(mc.stop)
        with suppress(PyChromecastError, OSError, RuntimeError):
            await asyncio.to_thread(cc.disconnect, 2)