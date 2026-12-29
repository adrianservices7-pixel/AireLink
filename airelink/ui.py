import os
import time
from pathlib import Path

import pywintypes
import qrcode
from PySide6.QtCore import QPropertyAnimation, Qt, QTimer
from PySide6.QtGui import QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QGraphicsOpacityEffect,
    QInputDialog,
    QKeySequenceEdit,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMenu,
    QMessageBox,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QSystemTrayIcon,
)

from .engine import Engine
from .model import (
    ASSETS,
    AUDIO,
    DATA,
    PHOTOS,
    PROFILES,
    VIDEO,
    Source,
    monitors,
    read_data,
    save_data,
    validate,
    windows,
)
from .platform_win import Shortcuts, VirtualScreen
from .widgets import Cover, Target, Tile, box, button, icon, label, stylesheet, tool


def combo(items):
    w = QComboBox()
    w.addItems(items)
    return w


def scroll(w):
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    area.setWidget(w)
    return area


def check(text, default=False):
    c = QCheckBox(text)
    c.setChecked(default)
    c.setCursor(Qt.PointingHandCursor)
    return c


def row(l, title, control):
    w, h = box(True)
    h.addWidget(label(title), 1)
    h.addWidget(control)
    control.setAccessibleName(title)
    l.addWidget(w)


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("AireLink")
        self.setWindowIcon(QIcon(str(ASSETS / "airelink.svg")))
        self.setMinimumSize(640, 500)
        self.pin_dialog = None
        self.engine = Engine()
        self.engine.event.connect(self.receive)
        self.virtual = VirtualScreen()
        self.pending_display = False
        self.previous_source = None
        self.display_attempt = 0
        self.config = read_data("preferences", {})
        self.busy = self.scanning = self.exiting = self.advance = False
        self.qr_url = self.rtt = self.stats = ""
        self.targets = []
        self.files = []
        self.selected = set()
        self.source = Source("Pantalla", "Pantalla 1", next(iter(monitors()), ""))
        self.setup()
        self.select(self.source)
        self.tray_menu()
        self.shortcuts = Shortcuts([self.stop, self.repeat])
        QApplication.instance().installNativeEventFilter(self.shortcuts)
        self.apply()
        self.page(0)
        self.refresh()
        self.engine.launch(self.engine.check())
        self.clock = QTimer(self)
        self.clock.timeout.connect(self.tick)
        self.clock.start(1000)
        self.search = QTimer(self)
        self.search.timeout.connect(lambda: self.refresh(False))
        self.search.start(45000)
        self.resize(
            min(1184, self.screen().availableSize().width() - 40),
            min(768, self.screen().availableSize().height() - 64),
        )

    def setup(self):
        base, l = box(True)
        l.setSpacing(0)
        self.setCentralWidget(base)
        self.side, sl = box(False, "side", 16, 8)
        l.addWidget(self.side)
        logo, ll = box(True, "", 8, 8)
        mark = label("")
        mark.setPixmap(self.windowIcon().pixmap(40, 40))
        ll.addWidget(mark)
        self.brand = label("AireLink", "brand")
        ll.addWidget(self.brand, 1)
        sl.addWidget(logo)
        sl.addSpacing(32)
        self.nav = []
        self.names = ["Transmitir", "Cola", "Diagnóstico", "Ajustes"]
        for i, glyph in enumerate(["cast", "queue", "activity", "settings"]):
            b = button("", lambda n=i: self.page(n), glyph, "nav")
            b.setCheckable(True)
            b.setAccessibleName(self.names[i])
            b.setToolTip(self.names[i] + "  ·  Ctrl+" + str(i + 1))
            self.nav.append(b)
            sl.addWidget(b)
            QShortcut(
                QKeySequence(f"Ctrl+{i + 1}"), self, activated=lambda n=i: self.page(n)
            )
        sl.addStretch()
        self.again = button("", self.repeat, "refresh", "nav")
        self.again.setToolTip("Repetir último envío")
        self.again.setAccessibleName("Repetir último envío")
        sl.addWidget(self.again)
        self.local = label("   ●   Red local", "muted")
        sl.addWidget(self.local)
        sl.addSpacing(8)
        content, self.body = box(False, "", 32, 24)
        l.addWidget(scroll(content), 1)
        head, hl = box(True)
        self.heading = label("Transmitir", "title")
        hl.addWidget(self.heading, 1)
        self.status = label("●   En espera", "badge")
        hl.addWidget(self.status)
        hl.addWidget(tool("Mini controlador", self.small, "mini"))
        hl.addWidget(tool("Minimizar a la bandeja", self.hide, "down"))
        self.body.addWidget(head)
        self.pages = QStackedWidget()
        self.body.addWidget(self.pages, 1)
        self.home()
        self.library()
        self.diagnostics()
        self.settings()
        self.message = label("", "muted")
        self.message.setWordWrap(True)
        self.body.addWidget(self.message)
        self.mini = QDialog(self, Qt.Tool | Qt.WindowStaysOnTopHint)
        self.mini.setWindowTitle("AireLink")
        self.mini.rejected.connect(self.restore)
        _mw, ml = box(True, "", 8)
        self.mini.setLayout(ml)
        self.mini_status = label("En espera")
        ml.addWidget(self.mini_status)
        ml.addWidget(tool("Siguiente", self.next, "next"))
        ml.addWidget(tool("Detener de inmediato", self.stop, "stop"))
        ml.addWidget(tool("Mostrar AireLink", self.restore, "expand"))

    def home(self):
        home, v = box(False, "", 0, 16)
        self.pages.addWidget(home)
        top, self.panels = box(True, "", 0, 16)
        v.addWidget(top, 1)
        left, a = box(False, "panel", 24, 16)
        self.panels.addWidget(left, 11)
        h, line = box(True)
        line.addWidget(label("Origen", "section"), 1)
        self.extra = button("Monitor extra", self.virtual_action, "plus", "flat")
        self.extra.setToolTip(
            "Extender el escritorio a la TV seleccionada. Windows solicitará permiso para la pantalla temporal."
        )
        line.addWidget(self.extra)
        a.addWidget(h)
        tiles, t = box(True)
        self.tiles = []
        for name, glyph in zip(
            ["Pantalla", "Ventana", "Archivo", "Audio"],
            ["monitor", "window", "file", "audio"],
        ):
            b = Tile(name, glyph)
            b.clicked.connect(lambda _, n=name: self.choose(n))
            self.tiles.append(b)
            t.addWidget(b, 1)
        a.addWidget(tiles)
        self.cover = Cover()
        self.cover.clicked.connect(lambda: self.choose(self.source.kind))
        a.addWidget(self.cover, 1)
        options, o = box(True)
        self.sound = combo(["Solo en la TV", "Solo en este PC", "En la TV y el PC"])
        self.sound.setCurrentIndex(self.config.get("audio", 0))
        self.sound.setAccessibleName("Salida de audio")
        self.sound.setToolTip(
            "Dónde se oye el sonido del PC. «Solo en la TV» silencia este equipo "
            "mientras transmites y lo restaura al detener."
        )
        self.sound.currentIndexChanged.connect(self.save_audio)
        self.sound_field, sf = box(True)
        sf.addWidget(label("Audio", "muted"))
        sf.addWidget(self.sound)
        self.private = check("Modo privado")
        self.private.setToolTip(
            "Desactiva el QR y el guardado de envíos y nuevas vinculaciones."
        )
        o.addWidget(self.sound_field)
        o.addStretch()
        o.addWidget(self.private)
        a.addWidget(options)
        right, b = box(False, "panel", 24, 16)
        self.panels.addWidget(right, 10)
        head, hd = box(True)
        hd.addWidget(label("Destinos", "section"))
        self.count = label("", "muted")
        hd.addWidget(self.count)
        hd.addStretch()
        self.reload = tool("Volver a buscar", self.refresh, "refresh")
        hd.addWidget(self.reload)
        b.addWidget(head)
        self.listbox, self.rows = box()
        self.receiver_area = scroll(self.listbox)
        self.receiver_area.setMinimumHeight(200)
        b.addWidget(self.receiver_area, 1)
        self.info = label("Buscando en la red local…", "muted")
        b.addWidget(self.info)
        bar, self.controls = box(True, "panel", 16, 16)
        v.addWidget(bar)
        fields, f = box(True, "", 0, 16)
        self.controls.addWidget(fields, 1)
        self.profile = combo(PROFILES)
        self.profile.setAccessibleName("Perfil")
        self.timer = combo(
            ["Sin límite", "15 min", "30 min", "60 min", "90 min", "120 min"]
        )
        self.timer.setAccessibleName("Temporizador")
        self.timer.currentIndexChanged.connect(self.reset_timer)
        for title, widget in [("Perfil", self.profile), ("Temporizador", self.timer)]:
            field, fl = box()
            fl.addWidget(label(title, "muted"))
            fl.addWidget(widget)
            f.addWidget(field, 1)
        actions, al = box(True)
        self.forward = tool("Siguiente archivo", self.next, "next")
        self.forward.hide()
        al.addWidget(self.forward)
        self.qrbutton = tool("Control desde el celular", self.qr, "qr")
        al.addWidget(self.qrbutton)
        self.send = button("Transmitir", self.toggle, "cast", "primary")
        self.send.setMinimumWidth(176)
        al.addWidget(self.send, 1)
        self.controls.addWidget(actions)
        self.metrics = label("", "muted")
        self.metrics.setWordWrap(True)
        self.metrics.hide()
        v.addWidget(self.metrics)
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.toggle)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh)
        QShortcut(QKeySequence("Ctrl+O"), self, activated=self.add_files)

    def library(self):
        page, l = box(False, "panel", 24, 16)
        self.pages.addWidget(page)
        self.queue = QListWidget()
        self.queue.setAccessibleName("Archivos en orden de reproducción")
        self.queue.itemDoubleClicked.connect(lambda _: self.use_file())
        self.empty = label(
            "Añade vídeos, fotos o música para iniciar una cola.", "muted"
        )
        l.addWidget(self.empty)
        l.addWidget(self.queue, 1)
        actions, h = box(True)
        h.addWidget(button("Añadir", self.add_files, "plus", "primary"))
        h.addWidget(button("Elegir", self.use_file))
        h.addWidget(button("Quitar", self.remove_file))
        h.addWidget(tool("Siguiente", self.next, "next"))
        l.addWidget(actions)

    def diagnostics(self):
        page, l = box(False, "panel", 24, 16)
        self.pages.addWidget(page)
        self.diag = label("Buscando receptores…", "section")
        self.diag.setWordWrap(True)
        self.hardware = label("Comprobando el codificador…")
        l.addWidget(self.diag)
        l.addWidget(self.hardware)
        self.network = label("Comprobando red local…", "muted")
        self.network.setWordWrap(True)
        l.addWidget(self.network)
        for title, help_text in [
            (
                "Red local",
                "Conecta el PC y el receptor a la misma red. Evita el aislamiento de clientes y las redes de invitados.",
            ),
            (
                "Firewall",
                "En una red privada de confianza permite AireLink y mDNS (UDP 5353). La reproducción local requiere acceso al puerto TCP temporal del PC.",
            ),
            (
                "Televisor",
                "Activa AirPlay con código en pantalla o Google Cast. Las bocinas admiten solo audio. Para volver a emparejar, olvida las vinculaciones en Ajustes.",
            ),
        ]:
            l.addWidget(label(title, "section"))
            help_label = label(help_text, "muted")
            help_label.setWordWrap(True)
            l.addWidget(help_label)
        l.addStretch()
        tools, h = box(True)
        h.addWidget(button("Red", lambda: os.startfile("ms-settings:network-status")))
        h.addWidget(
            button("Firewall", lambda: os.startfile("windowsdefender://network"))
        )
        h.addWidget(button("Revisar", self.refresh, "refresh", "primary"))
        l.addWidget(tools)

    def save_audio(self, index):
        self.config["audio"] = index
        save_data("preferences", self.config)

    def settings(self):
        page, l = box(False, "panel", 24, 8)
        self.pages.addWidget(page)
        self.theme = combo(["Oscuro", "Claro"])
        self.theme.setCurrentIndex(self.config.get("theme", 0))
        self.height_limit = combo(["720p", "1080p", "1440p", "2160p"])
        self.height_limit.setCurrentIndex(self.config.get("height", 1))
        self.sync = QSpinBox()
        self.sync.setRange(-1000, 1000)
        self.sync.setSingleStep(10)
        self.sync.setSuffix(" ms")
        self.sync.setValue(self.config.get("sync", 0))
        self.hotkeys = []
        row(l, "Tema", self.theme)
        row(l, "Resolución máxima", self.height_limit)
        row(l, "Audio en Cast y conversión", self.sync)
        for key, title, default in (
            ("panic", "Pánico", "Ctrl+Alt+F12"),
            ("repeat", "Repetir", "Ctrl+Alt+F9"),
        ):
            edit = QKeySequenceEdit(QKeySequence(self.config.get(key, default)))
            edit.setMaximumSequenceLength(1)
            self.hotkeys.append(edit)
            row(l, title, edit)
        self.remote = check(
            "Activar control por QR en la red local", self.config.get("qr", False)
        )
        self.notify = check(
            "Notificaciones de Windows", self.config.get("notify", True)
        )
        l.addWidget(self.remote)
        l.addWidget(self.notify)
        l.addStretch()
        buttons, h = box(True)
        h.addWidget(button("Olvidar vínculos e historial", self.forget))
        h.addWidget(button("Guardar", self.apply, None, "primary"))
        l.addWidget(buttons)

    def apply(self):
        seq = [e.keySequence() for e in self.hotkeys]
        if not self.shortcuts.configure(seq):
            self.shortcuts.configure(
                [
                    QKeySequence(self.config.get(k, v))
                    for k, v in [("panic", "Ctrl+Alt+F12"), ("repeat", "Ctrl+Alt+F9")]
                ]
            )
            self.message.setText(
                "Atajo ocupado o inválido. Usa un modificador y una letra o una tecla F."
            )
        else:
            self.config = {
                "theme": self.theme.currentIndex(),
                "audio": self.sound.currentIndex(),
                "height": self.height_limit.currentIndex(),
                "sync": self.sync.value(),
                "panic": seq[0].toString(),
                "repeat": seq[1].toString(),
                "qr": self.remote.isChecked(),
                "notify": self.notify.isChecked(),
            }
            save_data("preferences", self.config)
            self.message.setText(
                "Ajustes guardados. Los cambios de emisión se aplican al próximo envío."
            )
        QApplication.instance().setStyleSheet(stylesheet(self.config.get("theme", 0)))

    def forget(self):
        if self.busy:
            return self.note("Detén la sesión antes de borrar los vínculos.")
        for name in ("pairs", "last", "mirror.dat"):
            (DATA / name).unlink(missing_ok=True)
        self.note("Vinculaciones e historial eliminados de este PC.")

    def note(self, text):
        self.message.setText(text)

    def page(self, n):
        if n == 2:
            self.engine.launch(self.engine.network())
        self.heading.setText(self.names[n])
        self.pages.setCurrentIndex(n)
        self.pages.parentWidget().layout().invalidate()
        self.pages.setMinimumHeight(1056 if n == 0 and self.width() < 904 else 568)
        for i, b in enumerate(self.nav):
            b.setChecked(i == n)
            b.setIcon(
                icon(
                    ["cast", "queue", "activity", "settings"][i],
                    "#458fff" if n == i else "#8798b3",
                )
            )
        effect = QGraphicsOpacityEffect(self.pages)
        self.pages.setGraphicsEffect(effect)
        self.anim = QPropertyAnimation(effect, b"opacity", self)
        self.anim.setDuration(140)
        self.anim.setStartValue(0.6)
        self.anim.setEndValue(1.0)
        self.anim.finished.connect(lambda: self.pages.setGraphicsEffect(None))
        self.anim.start(QPropertyAnimation.DeleteWhenStopped)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        narrow = self.width() < 1056
        stack = self.width() < 904
        self.side.setFixedWidth(88 if narrow else 200)
        self.brand.setVisible(not narrow)
        self.local.setVisible(not narrow)
        for b, title in zip(self.nav + [self.again], self.names + ["Repetir envío"]):
            b.setText("" if narrow else "  " + title)
        self.panels.setDirection(
            QBoxLayout.TopToBottom if stack else QBoxLayout.LeftToRight
        )
        self.controls.setDirection(
            QBoxLayout.TopToBottom if stack else QBoxLayout.LeftToRight
        )
        self.pages.setMinimumHeight(
            1056 if stack and self.pages.currentIndex() == 0 else 568
        )
        pad = 16 if narrow else 32
        self.body.setContentsMargins(pad, pad, pad, pad)
        self.body.setSpacing(16 if narrow else 24)

    def choose(self, kind):
        self.select(self.source)
        if self.busy:
            return
        if kind == "Archivo":
            return self.add_files()
        if kind == "Audio":
            return self.select(Source(kind, "Audio del sistema"))
        if kind == "Pantalla":
            options = [
                Source(kind, f"Pantalla {i + 1}", m) for i, m in enumerate(monitors())
            ]
            names = [
                s.name + f"   ·   {r - x} × {b - y}"
                for s, (x, y, r, b) in zip(options, monitors().values())
            ]
        else:
            options = windows()
            names = [f"{i + 1}.  {s.name[:62]}" for i, s in enumerate(options)]
        if not names:
            return self.note(
                "No hay ventanas disponibles. Abre una aplicación primero."
            )
        choice, ok = QInputDialog.getItem(self, "Elegir origen", kind, names, 0, False)
        if ok:
            self.select(options[names.index(choice)])

    def select(self, s):
        self.source = s
        for b in self.tiles:
            b.setChecked(b.name == s.kind)
        self.cover.title = s.name
        if s.kind == "Pantalla":
            x, y, r, b = monitors().get(s.value, (0, 0, 0, 0))
            detail = f"{r - x} × {b - y}   ·   " + (
                "Principal" if s.value == next(iter(monitors()), "") else "Extendida"
            )
        elif s.file:
            detail = Path(s.value).suffix.upper()[1:] + "   ·   Cola de reproducción"
        elif s.audio:
            detail = "Salida predeterminada de Windows"
        else:
            detail = "Ventana de aplicación"
        self.cover.detail = detail
        self.cover.setAccessibleName(s.name + " " + detail)
        self.cover.setToolTip("Cambiar origen · Ilustración de escritorio")
        self.cover.update()
        self.sound_field.setVisible(not (s.file or s.audio))
        self.forward.setVisible(s.file and len(self.files) > 1)
        self.profile.setEnabled(not self.busy and not s.file and not s.audio)

    def add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Añadir a la cola",
            "",
            "Multimedia ("
            + " ".join("*" + s for s in sorted(AUDIO | PHOTOS | VIDEO))
            + ")",
        )
        if paths:
            first = len(self.files)
            self.files.extend(paths)
            self.queue.addItems([Path(p).name for p in paths])
            self.empty.hide()
            self.queue.setCurrentRow(first)
            if not self.busy:
                self.use_file()
            else:
                self.note("Archivos añadidos a la cola.")
            self.forward.setVisible(self.source.file and len(self.files) > 1)

    def use_file(self):
        i = self.queue.currentRow()
        if self.busy:
            return self.note("Detén la sesión para cambiar el origen.")
        if i < 0:
            return self.note("Selecciona un archivo de la cola.")
        self.position = i
        p = self.files[i]
        self.select(Source("Archivo", Path(p).name, p))
        self.page(0)

    def remove_file(self):
        i = self.queue.currentRow()
        if self.busy:
            return self.note("Detén la sesión para quitar archivos.")
        if i >= 0:
            self.files.pop(i)
            self.queue.takeItem(i)
            self.empty.setVisible(not self.files)
            if self.source.file:
                if self.files:
                    self.use_file()
                else:
                    self.select(
                        Source("Pantalla", "Pantalla 1", next(iter(monitors()), ""))
                    )

    def next(self):
        if self.pending_display:
            return
        if not self.source.file or self.position + 1 >= len(self.files):
            return self.note("No hay más archivos en la cola.")
        if self.busy:
            self.advance = True
            self.engine.stop()
        else:
            self.queue.setCurrentRow(self.position + 1)
            self.use_file()
            self.toggle()

    def virtual_action(self):
        if self.busy:
            return
        destinations = [b.device for b in self.targets if b.isChecked()]
        if not destinations:
            self.info.setText("Selecciona una TV para extender el escritorio.")
            if self.targets:
                self.targets[0].setFocus()
            return self.note(
                "Marca tu televisor en Destinos y vuelve a pulsar Monitor extra."
            )
        if any(d.audio_only for d in destinations):
            return self.note("El monitor extra necesita una TV. Desmarca las bocinas.")
        if (
            QMessageBox.question(
                self,
                "Extender el escritorio a la TV",
                "Se creará otra pantalla de Windows y se enviará a "
                + ", ".join(d.name for d in destinations)
                + ".\n\n"
                "Windows pedirá permiso para el controlador de pantalla MttVDD. Al detener se quitará la pantalla temporal y el controlador quedará disponible.\n\n¿Extender ahora?",
            )
            != QMessageBox.Yes
        ):
            return
        if self.busy or {d.key for d in destinations} != self.selected:
            return self.note("Los destinos cambiaron. Vuelve a elegir tu TV.")
        self.previous_source = self.source
        self.pending_display = True
        self.display_attempt += 1
        self.before = set(monitors())
        self.lock(True)
        self.receive("Conectando", "Creando una pantalla independiente en Windows…")
        try:
            self.virtual.start()
        except (OSError, pywintypes.error, pywintypes.com_error):
            return self.display_failed(
                "No se creó la pantalla. Comprueba el permiso de administrador."
            )
        self.wait_monitor(self.display_attempt, 60)

    def display_failed(self, text):
        self.receive("Error", text)
        self.receive("end", "error")

    def wait_monitor(self, attempt, n):
        if not self.pending_display or attempt != self.display_attempt:
            return
        code = self.virtual.exit_code()
        if code is not None:
            return self.display_failed(self.virtual.failure(code))
        current = monitors()
        name = self.virtual.find(self.before, current)
        if name:
            height = [720, 1080, 1440, 2160][self.config.get("height", 1)]
            try:
                self.virtual.configure(name, height)
            except (pywintypes.error, OSError):
                pass
            self.note("Pantalla creada. Esperando a que Windows aplique la resolución…")
            QTimer.singleShot(1200, lambda: self.project_monitor(attempt, name))
        elif n:
            QTimer.singleShot(400, lambda: self.wait_monitor(attempt, n - 1))
        else:
            self.display_failed(
                "La pantalla adicional no está activa. En Configuración de pantalla elige Extender."
            )

    def project_monitor(self, attempt, name):
        if not self.pending_display or attempt != self.display_attempt:
            return
        current = monitors()
        if self.virtual.find(self.before, current) != name:
            return self.display_failed(
                "Se desconectó el monitor extra antes de iniciar."
            )
        self.pending_display = False
        self.select(Source("Pantalla", "Monitor extra", name, extra=True))
        self.cover.detail += "   ·   Escritorio independiente"
        self.cover.update()
        self.extra.setText("En modo extendido")
        self.begin([b.device for b in self.targets if b.isChecked()])

    def refresh(self, manual=True):
        if self.scanning or self.busy:
            return
        self.scanning = True
        self.reload.setEnabled(False)
        self.info.setText("Buscando en la red local…")
        if manual:
            self.note("Buscando receptores AirPlay y Google Cast…")
        self.engine.launch(self.engine.scan())
        if self.pages.currentIndex() == 2:
            self.engine.launch(self.engine.network())

    def found(self, result):
        self.scanning = False
        self.reload.setEnabled(True)
        devices, errors = result
        if self.busy:
            return
        while self.rows.count():
            widget = self.rows.takeAt(0).widget()
            if widget:
                widget.deleteLater()
        self.targets = []
        self.selected.intersection_update(d.key for d in devices)
        for d in sorted(devices, key=lambda d: d.name.casefold()):
            b = Target(d)
            b.setChecked(d.key in self.selected)
            b.toggled.connect(self.update_selected)
            self.rows.addWidget(b)
            self.targets.append(b)
        if not devices:
            self.rows.addStretch()
            empty = label("Sin dispositivos disponibles", "section")
            empty.setAlignment(Qt.AlignCenter)
            self.rows.addWidget(empty)
            self.rows.addWidget(
                button("Revisar conexión", lambda: self.page(2), "activity", "flat")
            )
        self.rows.addStretch()
        self.count.setText(str(len(devices)))
        self.diag.setText(
            f"{len(devices)} receptores detectados"
            + (" · " + ", ".join(errors) if errors else "")
        )
        self.local.setText("   ●   Red local" if devices else "   ○   Sin destinos")
        self.local.setStyleSheet("color:#29bb8c" if devices else "")
        self.update_selected()
        if self.message.text().startswith("Buscando"):
            self.note(
                "Elige uno o varios destinos para transmitir."
                if devices
                else "Verifica que el PC y el receptor estén en la misma red."
            )

    def update_selected(self):
        self.selected = {b.device.key for b in self.targets if b.isChecked()}
        self.info.setText(
            (
                "1 seleccionado"
                if len(self.selected) == 1
                else f"{len(self.selected)} seleccionados"
            )
            if self.selected
            else "AirPlay   ·   Google Cast"
        )
        if self.selected:
            self.note(
                "Para detener de inmediato usa "
                + self.config.get("panic", "Ctrl+Alt+F12")
                + "."
            )

    def repeat(self):
        last = read_data("last")
        self.restore()
        if self.busy or self.scanning:
            return self.note("Espera a que termine la operación actual.")
        if not last or self.private.isChecked():
            return self.note("No hay un envío guardado disponible.")
        if not set(last["keys"]) <= {b.device.key for b in self.targets}:
            return self.note("Falta un destino del último envío. Vuelve a buscar.")
        s = Source(**last["source"])
        if s.extra:
            for b in self.targets:
                b.setChecked(b.device.key in last["keys"])
            self.profile.setCurrentText(last["profile"])
            self.page(0)
            return self.virtual_action()
        try:
            validate(s)
        except ValueError as exc:
            return self.note(str(exc))
        if s.file:
            self.position = len(self.files)
            self.files.append(s.value)
            self.queue.addItem(s.name)
            self.empty.hide()
        self.select(s)
        for b in self.targets:
            b.setChecked(b.device.key in last["keys"])
        self.profile.setCurrentText(last["profile"])
        self.page(0)
        self.toggle()

    def lock(self, on):
        self.busy = on
        for w in [
            self.sound,
            self.extra,
            self.cover,
            self.private,
            *self.tiles,
            *self.targets,
        ]:
            w.setEnabled(not on)
        self.profile.setEnabled(
            not on and not self.source.file and not self.source.audio
        )
        self.send.setText("Detener" if on else "Transmitir")
        self.send.setIcon(icon("stop" if on else "cast", "#ffffff"))
        self.send.setStyleSheet("background:#cc3953" if on else "")
        self.metrics.setVisible(on)
        self.metrics.setText("Esperando datos de la sesión…")
        self.stats = self.rtt = ""
        self.reset_timer()

    def reset_timer(self):
        mins = [0, 15, 30, 60, 90, 120][self.timer.currentIndex()]
        self.deadline = time.monotonic() + 60 * mins if mins else None
        self.started = time.monotonic()

    def tick(self):
        if not self.busy:
            return
        now = time.monotonic()
        if self.deadline and now >= self.deadline:
            self.deadline = None
            self.stop()
            return
        sec = int(self.deadline - now if self.deadline else now - self.started)
        self.metrics.setText(
            "   ·   ".join(
                x
                for x in (f"{sec // 60:02d}:{sec % 60:02d}", self.stats, self.rtt)
                if x
            )
        )

    def toggle(self):
        if self.busy:
            return self.stop()
        if not self.send.isEnabled():
            return
        targets = [b.device for b in self.targets if b.isChecked()]
        if not targets:
            self.note(
                "Selecciona un destino."
                if self.targets
                else "Busca un receptor en la misma red."
            )
            if self.targets:
                self.targets[0].setFocus()
            else:
                self.refresh()
            return
        self.lock(True)
        self.begin(targets)

    def begin(self, targets):
        self.receive("Conectando", "Preparando el envío…")
        opt = dict(
            self.config,
            private=self.private.isChecked(),
            sound=self.sound.currentIndex() != 1,
            mute_pc=self.sound.currentIndex() == 0,
            profile=self.profile.currentText(),
            height=[720, 1080, 1440, 2160][self.config.get("height", 1)],
            qr=self.config.get("qr", False),
            sync=self.config.get("sync", 0),
        )
        self.engine.launch(self.engine.run(self.source, targets, opt))

    def stop(self):
        self.advance = False
        if self.pending_display:
            return self.receive("end", "stop")
        if self.busy:
            self.receive("Deteniendo", "Cerrando la sesión…")
            self.engine.stop()

    def receive(self, kind, value):
        if kind == "network":
            return self.network.setText(value)
        if kind == "devices":
            return self.found(value)
        if kind == "encoder":
            return self.hardware.setText("Codificador   ·   " + value)
        if kind == "pin":
            self.restore()
            dialog = QInputDialog(self)
            dialog.setWindowTitle("Vincular con " + value)
            dialog.setLabelText("Código que aparece en el televisor")
            dialog.setTextEchoMode(QLineEdit.Password)
            self.pin_dialog = dialog
            ok = dialog.exec()
            self.pin_dialog = None
            self.engine.answer(dialog.textValue() if ok else "")
            dialog.deleteLater()
            return
        if kind == "command":
            return self.next() if value == "next" else self.stop()
        if kind in ("stats", "rtt", "qr"):
            setattr(self, "qr_url" if kind == "qr" else kind, value)
            return
        if kind == "end":
            if self.pin_dialog:
                self.pin_dialog.reject()
            deadline, started = self.deadline, self.started
            self.pending_display = False
            if self.previous_source:
                self.virtual.close()
                self.extra.setText("Monitor extra")
                self.select(self.previous_source)
                self.previous_source = None
            self.lock(False)
            if self.exiting:
                return self.close()
            if (
                self.advance
                or value == "next"
                and self.source.file
                and self.position + 1 < len(self.files)
            ):
                self.advance = False
                self.next()
                self.deadline, self.started = deadline, started
                return
            if value != "error":
                self.receive("En espera", "Sesión finalizada.")
            return
        self.status.setText("●   " + kind)
        self.mini_status.setText(kind)
        tint = {
            "Transmitiendo": "#26c995",
            "Error": "#f26874",
            "Recuperando": "#e6a444",
            "Conectando": "#448fff",
        }.get(kind)
        self.status.setStyleSheet("color:" + tint if tint else "")
        if kind == "Transmitiendo" and self.source.extra:
            value += "   ·   Mueve una ventana a la TV con Win + Mayús + →"
        self.note(value)
        if (
            kind in ("Transmitiendo", "Error")
            and self.config.get("notify", True)
            and not self.private.isChecked()
        ):
            self.tray.showMessage("AireLink", kind + " · " + value)

    def qr(self):
        if not self.qr_url:
            return self.note(
                "Activa el control QR en Ajustes antes de transmitir, sin modo privado."
            )
        code = qrcode.QRCode(border=4)
        code.add_data(self.qr_url)
        matrix = code.get_matrix()
        pix = QPixmap(len(matrix) * 6, len(matrix) * 6)
        pix.fill(Qt.white)
        p = QPainter(pix)
        for y, values in enumerate(matrix):
            for x, black in enumerate(values):
                if black:
                    p.fillRect(x * 6, y * 6, 6, 6, Qt.black)
        p.end()
        dialog = QMessageBox(self)
        dialog.setWindowTitle("Control desde el celular")
        dialog.setIconPixmap(pix)
        dialog.setText(
            "Escanea en tu red de confianza.\nCualquiera con el QR puede controlar el envío."
        )
        dialog.exec()

    def tray_menu(self):
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip("AireLink")
        self.menu = QMenu(self)
        for title, fn in [
            ("Abrir", self.restore),
            ("Repetir envío", self.repeat),
            ("Detener", self.stop),
            ("Salir", self.close),
        ]:
            self.menu.addAction(title, fn)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(
            lambda why: self.restore() if why == QSystemTrayIcon.Trigger else None
        )
        self.tray.show()

    def restore(self):
        self.mini.hide()
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def small(self):
        self.hide()
        self.mini.show()

    def closeEvent(self, e):
        if self.busy:
            e.ignore()
            self.exiting = True
            self.stop()
            return
        self.shortcuts.clear()
        self.virtual.close()
        self.tray.hide()
        self.mini.hide()
        e.accept()
        QApplication.quit()
