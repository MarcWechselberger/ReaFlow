
"""MPU6050-Treiber fuer MicroPython."""

import time


class MPU6050:
    ADDRESS = 0x68

    def __init__(self, i2c):
        self.i2c = i2c

        # Sensor aufwecken
        self.i2c.writeto_mem(self.ADDRESS, 0x6B, b"\x00")
        time.sleep_ms(100)

        # Digitaler Tiefpassfilter
        self.i2c.writeto_mem(self.ADDRESS, 0x1A, b"\x03")

        # Beschleunigung: +/- 2 g
        self.i2c.writeto_mem(self.ADDRESS, 0x1C, b"\x00")

        # Gyroskop: +/- 250 Grad/s
        self.i2c.writeto_mem(self.ADDRESS, 0x1B, b"\x00")

        time.sleep_ms(50)
        print("MPU6050 initialisiert!")

    @staticmethod
    def signed(high, low):
        value = (high << 8) | low

        if value >= 32768:
            value -= 65536

        return value

    def read_raw(self):
        data = self.i2c.readfrom_mem(
            self.ADDRESS,
            0x3B,
            14
        )

        ax = self.signed(data[0], data[1])
        ay = self.signed(data[2], data[3])
        az = self.signed(data[4], data[5])

        gx = self.signed(data[8], data[9])
        gy = self.signed(data[10], data[11])
        gz = self.signed(data[12], data[13])

        return ax, ay, az, gx, gy, gz

    def read(self):
        ax, ay, az, gx, gy, gz = self.read_raw()

        # Umrechnung in g und Grad/s
        return (
            ax / 16384.0,
            ay / 16384.0,
            az / 16384.0,
            gx / 131.0,
            gy / 131.0,
            gz / 131.0
        )

    def calibrate_accel(self, samples=100):
        """Mittelwert der ruhenden Beschleunigung bestimmen."""

        sx = 0.0
        sy = 0.0
        sz = 0.0

        for _ in range(samples):
            ax, ay, az, _, _, _ = self.read()

            sx += ax
            sy += ay
            sz += az

            time.sleep_ms(10)

        return (
            sx / samples,
            sy / samples,
            sz / samples
        )