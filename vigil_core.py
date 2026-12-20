"""Pure decision and serial-protocol logic for the VIGIL AI classroom prototype.

No webcam, GUI, serial library, or hardware is required to import this module.
All elapsed times must use the same monotonic clock.
"""

from dataclasses import dataclass
import math


BAUD = 9600
EAR_THRESHOLD = 0.21
WARNING_SECONDS = 0.5
DEFAULT_ALARM_DELAY = 1.5
OPEN_CONFIRM_SECONDS = 0.3
HEARTBEAT_SECONDS = 0.2
FRAME_FRESH_SECONDS = 0.5
ACK_FRESH_SECONDS = 0.8
BOOT_WAIT_SECONDS = 2.0
HANDSHAKE_TIMEOUT_SECONDS = 6.0
COMMAND_PWM = {"N": 180, "W": 90, "A": 0}


@dataclass(frozen=True)
class Decision:
    state: str
    command: str
    ear: float | None
    closed_seconds: float
    blink_count: int
    description: str


class EyeStateMachine:
    """EAR/time policy; an invalid observation removes permission for motion."""

    def __init__(self, alarm_delay=DEFAULT_ALARM_DELAY):
        self.blink_count = 0
        self.armed = False
        self.open_since = None
        self.closed_since = None
        self.closure_started_armed = False
        self.set_alarm_delay(alarm_delay)

    def set_alarm_delay(self, value):
        value = float(value)
        if not math.isfinite(value):
            raise ValueError("Alarm delay must be finite.")
        self.alarm_delay = min(3.5, max(0.6, value))

    def invalidate(self, reason="NO FACE"):
        self.armed = False
        self.open_since = None
        self.closed_since = None
        self.closure_started_armed = False
        descriptions = {
            "NO FACE": "Face not detected. Stop requested; open eyes must be confirmed again.",
            "CAMERA ERROR": "Camera observation unavailable. Stop requested.",
            "STALE FRAME": "Camera processing is too slow or has paused. Stop requested.",
            "STOPPED": "Camera monitoring stopped. Stop requested.",
            "WAITING": "Waiting for a fresh face observation and confirmed open eyes.",
            "CONTROLLER FAULT": "Controller connection needs attention. Stop requested.",
        }
        return Decision(reason, "A", None, 0.0, self.blink_count,
                        descriptions.get(reason, "Stop requested; open eyes must be confirmed again."))

    def update(self, ear, now):
        if ear is None:
            return self.invalidate("NO FACE")
        ear, now = float(ear), float(now)
        if not math.isfinite(ear) or ear < 0 or not math.isfinite(now):
            return self.invalidate("CAMERA ERROR")

        if ear < EAR_THRESHOLD:
            self.open_since = None
            if self.closed_since is None:
                self.closed_since = now
                self.closure_started_armed = self.armed
            duration = max(0.0, now - self.closed_since)
            if duration >= self.alarm_delay:
                self.armed = False
                state, command = "ALARM", "A"
                description = "Eyes closed too long. Stop and alarm requested."
            elif duration >= WARNING_SECONDS:
                state = "DROWSY"
                command = "W" if self.armed else "A"
                description = ("Sustained eye closure. Slow command requested."
                               if self.armed else
                               "Eyes closed. Motion remains stopped until open eyes are confirmed.")
            elif self.armed:
                state, command = "BLINKING", "N"
                description = "Brief blink within the grace period. Normal command maintained."
            else:
                state, command = "WAITING", "A"
                description = "Eyes closed. Open eyes must be confirmed before motion."
            return Decision(state, command, ear, duration, self.blink_count, description)

        if self.closed_since is not None:
            duration = max(0.0, now - self.closed_since)
            if self.closure_started_armed and 0.05 <= duration < WARNING_SECONDS:
                self.blink_count += 1
            self.closed_since = None
            self.closure_started_armed = False

        if not self.armed:
            if self.open_since is None:
                self.open_since = now
            if now - self.open_since + 1e-9 < OPEN_CONFIRM_SECONDS:
                return Decision("VERIFYING", "A", ear, 0.0, self.blink_count,
                                "Confirming open eyes for 0.3 seconds. Stop command maintained.")
            self.armed = True

        return Decision("AWAKE", "N", ear, 0.0, self.blink_count,
                        "Eyes open. Normal command requested.")


class ControllerSession:
    """Pure host-side watchdog/handshake state. The caller performs serial I/O.

    Call next_command regularly from the GUI event loop, then sent only after a
    successful write. A moving command always requires a recent camera sample.
    A connection fault is latched until begin is called for a new connection.
    """

    def __init__(self):
        self.state = "DISCONNECTED"
        self.fault_reason = ""
        self.started_at = None
        self.seen_ready = False
        self.handshake_ack = False
        self.last_sent_at = None
        self.last_sent_command = None
        self.last_ack_at = None
        self.ack_command = None
        self.ack_pwm = None

    def begin(self, now):
        self.__init__()
        self.state = "CONNECTING"
        self.started_at = float(now)

    def fail(self, reason):
        self.state = "FAULT"
        self.fault_reason = reason

    def feed_line(self, line, now):
        if self.state in ("FAULT", "DISCONNECTED"):
            return "IGNORED"
        line = line.strip()
        if line == "READY,VIGIL,1":
            reset = self.state == "READY"
            if reset:
                self.begin(now)
            self.seen_ready = True
            self.handshake_ack = False
            return "RESET" if reset else "READY"
        if line == "TIMEOUT,A,0":
            if self.state == "CONNECTING":
                # The MCU can time out while its USB reset/boot is settling.
                # It is already stopped; an A probe must still be acknowledged.
                self.handshake_ack = False
                return "BOOT_TIMEOUT"
            self.fail("Controller watchdog stopped the motor. Reconnect to resume.")
            return "TIMEOUT"
        if line.startswith("ERR,"):
            self.fail("Controller rejected a command. Check firmware and reconnect: " + line)
            return "ERROR"
        fields = line.split(",")
        if len(fields) != 3 or fields[0] != "ACK" or fields[1] not in COMMAND_PWM:
            return "IGNORED"
        try:
            pwm = int(fields[2])
        except ValueError:
            return "IGNORED"
        command = fields[1]
        if pwm != COMMAND_PWM[command] or not self.seen_ready:
            return "IGNORED"
        self.last_ack_at = float(now)
        self.ack_command, self.ack_pwm = command, pwm
        if command == "A":
            self.handshake_ack = True
        return "ACK"

    def next_command(self, now, requested="A", observation_at=None):
        if self.state in ("FAULT", "DISCONNECTED"):
            return None
        if requested not in COMMAND_PWM:
            requested = "A"
        if self.state == "CONNECTING":
            if (self.seen_ready and self.handshake_ack
                    and self.last_ack_at is not None
                    and now - self.last_ack_at <= ACK_FRESH_SECONDS
                    and now - self.started_at >= BOOT_WAIT_SECONDS):
                self.state = "READY"
            elif now - self.started_at >= HANDSHAKE_TIMEOUT_SECONDS:
                self.fail("VIGIL firmware handshake not received. Upload the supplied sketch, then reconnect.")
                return None
        if self.state == "READY" and (
                self.last_ack_at is None or now - self.last_ack_at > ACK_FRESH_SECONDS):
            self.fail("Controller acknowledgements stopped. Reconnect to resume.")
            return None
        fresh = (observation_at is not None
                 and 0.0 <= now - observation_at <= FRAME_FRESH_SECONDS)
        effective = requested if self.state == "READY" and fresh else "A"
        if (self.last_sent_at is None or effective != self.last_sent_command
                or now - self.last_sent_at >= HEARTBEAT_SECONDS - 1e-9):
            return effective
        return None

    def sent(self, command, now):
        self.last_sent_command = command
        self.last_sent_at = float(now)

    def acknowledged(self, now):
        return (self.state == "READY" and self.last_ack_at is not None
                and 0.0 <= now - self.last_ack_at <= ACK_FRESH_SECONDS
                and self.ack_command == self.last_sent_command)
