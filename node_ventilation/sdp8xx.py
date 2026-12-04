"""Treiber fuer den Differenzdrucksensor SDP810 (I2C 0x25)."""
import time


class SDP810:
    ADDRESS = 0x25
    CMD_START = 0x3615  # Differential pressure, averaging
    CMD_STOP = 0x3FF9
    TEMPERATURE_SCALE = 200

    def __init__(self, i2c, address=ADDRESS):
        self.i2c = i2c
        self.address = address
        self.buffer = bytearray(9)

    def _send_command(self, command):
        self.i2c.writeto(self.address, bytes((command >> 8, command & 0xFF)))

    def start(self):
        """Start continuous measurement; allow first result to settle."""
        self._send_command(self.CMD_START)
        time.sleep_ms(30)

    def stop(self):
        """Stop continuous measurement."""
        self._send_command(self.CMD_STOP)
        time.sleep_ms(2)

    @staticmethod
    def _crc8(data):
        crc = 0xFF
        for byte in data:
            crc ^= byte
            for _ in range(8):
                crc = ((crc << 1) ^ (0x31 if crc & 0x80 else 0)) & 0xFF
        return crc

    @staticmethod
    def _signed16(high, low):
        value = (high << 8) | low
        return value - 65536 if value >= 32768 else value

    def read(self):
        """Return (differential pressure in Pa, temperature in deg C).

        Raises OSError on I2C errors and ValueError on invalid data.
        Call start() before reading.
        """
        self.i2c.readfrom_into(self.address, self.buffer)
        data = self.buffer
        for i in (0, 3, 6):
            if self._crc8(data[i:i + 2]) != data[i + 2]:
                raise ValueError('SDP810 CRC error')
        pressure = self._signed16(data[0], data[1])
        temperature = self._signed16(data[3], data[4])
        scale = (data[6] << 8) | data[7]
        if scale != 60:
            raise ValueError('Unexpected SDP810-500Pa pressure scale')
        return pressure / scale, temperature / self.TEMPERATURE_SCALE

    def read_pressure(self):
        """Return differential pressure in Pa (signed)."""
        return self.read()[0]