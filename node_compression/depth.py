"""Zykluserkennung und Integration zur Kompressionstiefe. Frei von machine-Importen halten."""
"""Kompressionserkennung mit FSR und MPU6050."""

class CompressionProcessor:

    def __init__(
        self,
        press_threshold=700,
        rearm_threshold=500,
        release_threshold=300,
        axis=2,
        ticks_diff=None
    ):

        self.press_threshold = press_threshold
        self.rearm_threshold = rearm_threshold
        self.release_threshold = release_threshold

        self.axis = axis

        self.diff = ticks_diff or (
            lambda a, b: a - b
        )

        self.pressed = False

        self.last_press_ms = None
        self.last_sample_ms = None

        self.rate_per_min = 0.0
        self.total_compressions = 0

        self.accel_offset = 0.0

        self.velocity = 0.0
        self.position = 0.0
        self.max_position = 0.0

    def set_accel_offset(self, xyz_g):
        self.accel_offset = xyz_g[self.axis]

    def update(self, fsr_value, accel_xyz_g, now_ms):

        accel = (
            accel_xyz_g[self.axis]
            - self.accel_offset
        )

        # -------------------------------------------------
        # Druckbeginn erkennen
        # -------------------------------------------------

        if not self.pressed:

            if fsr_value >= self.press_threshold:

                self.pressed = True

                self.total_compressions += 1

                self.velocity = 0.0
                self.position = 0.0
                self.max_position = 0.0

                self.last_sample_ms = now_ms

                # Frequenz berechnen
                if self.last_press_ms is not None:

                    interval = self.diff(
                        now_ms,
                        self.last_press_ms
                    )

                    if interval > 0:
                        self.rate_per_min = (
                            60000.0 / interval
                        )

                self.last_press_ms = now_ms

            return None

        # -------------------------------------------------
        # Beschleunigung integrieren
        # -------------------------------------------------

        dt_ms = self.diff(
            now_ms,
            self.last_sample_ms
        )

        self.last_sample_ms = now_ms

        if 0 < dt_ms <= 100:

            dt = dt_ms / 1000.0

            acceleration = accel * 9.80665

            self.velocity += acceleration * dt

            self.position += self.velocity * dt

            if abs(self.position) > self.max_position:
                self.max_position = abs(self.position)

        # -------------------------------------------------
        # Ende des Druckzyklus erkennen
        # -------------------------------------------------

        if fsr_value <= self.rearm_threshold:

            self.pressed = False

            depth_mm = self.max_position * 1000.0

            # Plausibilitaetsbegrenzung
            if depth_mm < 0:
                depth_mm = 0.0

            if depth_mm > 200:
                depth_mm = 200.0

            # Nicht vollstaendig entlastet?
            not_released = (
                fsr_value > self.release_threshold
            )

            return (
                depth_mm,
                self.rate_per_min,
                not_released
            )

        return None