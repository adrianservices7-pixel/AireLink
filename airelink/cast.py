"""Cast Streaming. Wire format per Chromium Open Screen streaming_session_protocol."""

import asyncio
import secrets
import struct
import time
from contextlib import suppress

import pychromecast
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from pychromecast.controllers import BaseController
from pychromecast.error import PyChromecastError


def offer(width, height, fps, rate, delay, sound):
    streams = []
    for kind in ["audio", "video"] if sound else ["video"]:
        audio = kind == "audio"
        stream = {
            "index": len(streams),
            "type": kind + "_source",
            "rtpProfile": "cast",
            "targetDelay": delay,
            "ssrc": secrets.randbelow(2**31 - 2) + 1,
            "aesKey": secrets.token_hex(16),
            "aesIvMask": secrets.token_hex(16),
        }
        if audio:
            stream.update(
                codecName="opus",
                rtpPayloadType=96,
                channels=2,
                bitRate=128000,
                timeBase="1/48000",
            )
        else:
            stream.update(
                codecName="h264",
                rtpPayloadType=101,
                maxFrameRate=str(fps),
                maxBitRate=rate,
                timeBase="1/90000",
                resolutions=[{"width": width, "height": height}],
            )
        streams.append(stream)
    return {
        "type": "OFFER",
        "seqNum": secrets.randbelow(2**30),
        "offer": {"castMode": "mirroring", "supportedStreams": streams},
    }


class Control(BaseController):
    def __init__(self):
        super().__init__(
            "urn:x-cast:com.google.cast.webrtc", "0F5096E8", app_must_match=True
        )
        self.loop = asyncio.get_running_loop()
        self.answer = self.loop.create_future()

    def receive_message(self, message, data):
        if data.get("type") != "ANSWER":
            return False
        self.loop.call_soon_threadsafe(self.accept, data)
        return True

    def accept(self, data):
        if not self.answer.done():
            self.answer.set_result(data)


class Track:
    def __init__(self, params, receiver, send):
        self.send = send
        self.pt = params["rtpPayloadType"]
        self.ssrc = params["ssrc"]
        self.receiver = receiver
        self.rate = 48000 if self.pt == 96 else 90000
        self.key = algorithms.AES(bytes.fromhex(params["aesKey"]))
        self.mask = int(params["aesIvMask"], 16)
        self.seq = secrets.randbits(16)
        self.index = self.count = self.octets = self.last_report = 0
        self.cache = {}
        self.last_ack = time.monotonic()
        self.confirmed = False
        self.retries = 0

    def push(self, frame, key, stamp):
        # Fresh session key per track. Frame counter occupies bytes 8..11.
        if self.index >= 2**32:
            raise RuntimeError("Renueva la sesión Cast.")
        iv = (self.mask ^ (self.index << 32)).to_bytes(16, "big")
        cipher = Cipher(self.key, modes.CTR(iv)).encryptor()
        data = cipher.update(frame) + cipher.finalize()
        ticks = int(stamp * self.rate) & 0xFFFFFFFF
        if time.monotonic() - self.last_report > 0.25:
            ntp = int((time.time() + 2208988800) * 2**32) & 0xFFFFFFFFFFFFFFFF
            self.send(
                struct.pack(
                    "!BBHIQIII",
                    128,
                    200,
                    6,
                    self.ssrc,
                    ntp,
                    ticks,
                    self.count & 0xFFFFFFFF,
                    self.octets & 0xFFFFFFFF,
                )
            )
            self.last_report = time.monotonic()
        fid = self.index & 255
        last = (len(data) - 1) // 1200
        if last > 65534:
            raise ValueError("Fotograma demasiado grande.")
        packets = []
        for i in range(last + 1):
            part = data[i * 1200 : i * 1200 + 1200]
            header = struct.pack(
                "!BBHIIBBHHB",
                128,
                self.pt | (128 if i == last else 0),
                self.seq,
                ticks,
                self.ssrc,
                192 if key else 64,
                fid,
                i,
                last,
                fid if key else (fid - 1) & 255,
            )
            packets.append(header + part)
            self.send(packets[-1])
            self.seq = (self.seq + 1) & 65535
            self.count += 1
            self.octets += len(part)
        self.cache[fid] = packets
        self.cache.pop((fid - 32) & 255, None)
        self.index += 1

    def feedback(self, packet):
        if (
            len(packet) < 20
            or packet[12:16] != b"CAST"
            or struct.unpack_from("!II", packet, 4) != (self.receiver, self.ssrc)
        ):
            return
        self.last_ack = time.monotonic()
        self.confirmed = True
        budget = 128
        for off in range(20, min(len(packet) - 3, 20 + 4 * packet[17]), 4):
            fid, pid, bits = struct.unpack_from("!BHB", packet, off)
            packets = self.cache.get(fid, [])
            ids = (
                range(len(packets))
                if pid == 65535
                else [pid] + [pid + 1 + i for i in range(8) if bits & (1 << i)]
            )
            for i in ids:
                if budget <= 0:
                    return
                if i < len(packets):
                    self.send(packets[i])
                    self.retries += 1
                    budget -= 1


class CastMirror(asyncio.DatagramProtocol):
    def __init__(self, device):
        self.device = device
        self.transport = self.cc = self.video = self.audio = None
        self.session = None

    def datagram_received(self, data, addr):
        while len(data) >= 4:
            size = (int.from_bytes(data[2:4], "big") + 1) * 4
            if size > len(data):
                break
            if data[1] == 206:
                for track in (self.video, self.audio):
                    if track:
                        track.feedback(data[:size])
            data = data[size:]

    async def start(self, request):
        control = Control()
        self.cc = await asyncio.to_thread(
            pychromecast.get_chromecast_from_cast_info,
            self.device.info,
            None,
            tries=2,
            timeout=4,
            retry_wait=1,
        )
        self.cc.register_handler(control)
        await asyncio.to_thread(self.cc.wait, 10)
        await asyncio.to_thread(control.send_message, request, no_add_request_id=True)
        response = await asyncio.wait_for(control.answer, 14)
        self.session = self.cc.status.session_id
        if (
            response.get("seqNum") != request["seqNum"]
            or response.get("result") != "ok"
        ):
            raise ValueError("El dispositivo rechazó Cast Streaming.")
        answer = response["answer"]
        port = answer["udpPort"]
        if not 1024 <= port <= 65535:
            raise ValueError("Puerto Cast no válido.")
        self.transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
            lambda: self, remote_addr=(self.device.host, port)
        )
        for ix, ssrc in zip(answer["sendIndexes"], answer["ssrcs"], strict=True):
            stream = request["offer"]["supportedStreams"][ix]
            track = Track(stream, ssrc, self.transport.sendto)
            if track.pt == 96:
                self.audio = track
            else:
                self.video = track
        if not self.video:
            raise ValueError("El receptor no aceptó vídeo H.264.")
        return answer.get("constraints", {}).get("video", {})

    async def close(self):
        if self.transport:
            self.transport.close()
        if self.cc:
            try:
                status = self.cc.status
                if (
                    status
                    and status.app_id == "0F5096E8"
                    and self.session
                    and status.session_id == self.session
                ):
                    await asyncio.to_thread(self.cc.quit_app, timeout=2)
            finally:
                with suppress(PyChromecastError, OSError, RuntimeError):
                    await asyncio.to_thread(self.cc.disconnect, 2)
