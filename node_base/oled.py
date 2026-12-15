"""Treiber für 128x64-OLEDs mit SH1106 oder SSD1306 über I2C (MicroPython).

Beide Chips werden im Page-Modus beschrieben: 8 Pages zu je 8 Pixelzeilen.
Der SH1106 hat 132 Spalten RAM, das sichtbare Bild beginnt bei Spalte 2.
Der SSD1306 hat genau 128 Spalten und braucht die eingebaute Ladungspumpe.

Die Klasse ist ein framebuf.FrameBuffer: gezeichnet wird mit fill(), text(),
hline(), fill_rect() usw. in den RAM des ESP32, erst show() überträgt das Bild.

    from machine import I2C, Pin
    from oled import OLED
    i2c = I2C(0, sda=Pin(21), scl=Pin(22), freq=400_000)
    d = OLED(i2c, chip="sh1106")
    d.text("Hallo", 0, 0)
    d.show()
"""

import framebuf

SH1106 = "sh1106"
SSD1306 = "ssd1306"

_CONTROL_CMD = 0x80   # Steuerbyte: ein Kommandobyte folgt
_CONTROL_DATA = 0x40  # Steuerbyte: Bilddaten folgen


class OLED(framebuf.FrameBuffer):
    """128x64-OLED (SH1106 oder SSD1306) am I2C-Bus.

    i2c:   machine.I2C
    addr:  meist 0x3C, selten 0x3D
    chip:  "sh1106" (typisch für 1,3 Zoll) oder "ssd1306" (typisch für 0,96 Zoll)
    flip:  True dreht das Bild um 180 Grad
    """

    def __init__(self, i2c, addr=0x3C, chip=SH1106, width=128, height=64,
                 flip=False):
        if chip not in (SH1106, SSD1306):
            raise ValueError("unbekannter Chip %r" % chip)
        self.i2c = i2c
        self.addr = addr
        self.chip = chip
        self.width = width
        self.height = height
        self.pages = height // 8
        self.col_offset = 2 if chip == SH1106 else 0
        self.buffer = bytearray(width * self.pages)
        self._mv = memoryview(self.buffer)
        self._cmd = bytearray(2)
        self._cmd[0] = _CONTROL_CMD
        super().__init__(self.buffer, width, height, framebuf.MONO_VLSB)
        self.init_display(flip)

    # --- Low-Level ---------------------------------------------------------

    def write_cmd(self, *cmds):
        for c in cmds:
            self._cmd[1] = c
            self.i2c.writeto(self.addr, self._cmd)

    def init_display(self, flip=False):
        self.write_cmd(
            0xAE,                    # Anzeige aus
            0xD5, 0x80,              # Taktteiler / Oszillator
            0xA8, self.height - 1,   # Multiplex-Verhältnis
            0xD3, 0x00,              # Anzeige-Offset
            0x40,                    # Startzeile 0
        )
        if self.chip == SSD1306:
            self.write_cmd(
                0x8D, 0x14,          # Ladungspumpe an
                0x20, 0x02,          # Page-Adressierung (wie SH1106)
            )
        else:
            self.write_cmd(0xAD, 0x8B)  # DC-DC-Wandler an
        self.rotate(flip)
        self.write_cmd(
            0xDA, 0x12,              # COM-Pins: alternativ
            0x81, 0xCF,              # Kontrast
            0xD9, 0xF1 if self.chip == SSD1306 else 0x22,  # Precharge
            0xDB, 0x40,              # VCOMH
            0xA4,                    # Bild aus dem RAM anzeigen
            0xA6,                    # normal, nicht invertiert
        )
        self.fill(0)
        self.show()
        self.write_cmd(0xAF)         # Anzeige an

    # --- Öffentliche Schnittstelle -------------------------------------------

    def show(self):
        """Framebuffer Page für Page aufs Display übertragen (~25 ms bei 400 kHz)."""
        w = self.width
        col = self.col_offset
        for page in range(self.pages):
            self.write_cmd(0xB0 | page, col & 0x0F, 0x10 | (col >> 4))
            self.i2c.writevto(
                self.addr,
                (b"\x40", self._mv[page * w:(page + 1) * w]))

    def poweroff(self):
        self.write_cmd(0xAE)

    def poweron(self):
        self.write_cmd(0xAF)

    def contrast(self, value):
        """Helligkeit 0..255."""
        self.write_cmd(0x81, value & 0xFF)

    def invert(self, on):
        self.write_cmd(0xA7 if on else 0xA6)

    def rotate(self, flip):
        """flip=True dreht das Bild um 180 Grad (Display steht auf dem Kopf)."""
        if flip:
            self.write_cmd(0xA0, 0xC0)
        else:
            self.write_cmd(0xA1, 0xC8)
