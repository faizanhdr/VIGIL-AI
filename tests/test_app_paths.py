"""Exercise real application callbacks with fake camera, UI, clock and serial.

No window, webcam, MediaPipe runtime, or physical controller is opened. These
regressions verify that the application's I/O paths honor the tested core policy.
"""
from contextlib import ExitStack
import pathlib
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import vigil_ai as application
from vigil_core import ControllerSession, EyeStateMachine


class Widget:
    def __init__(self):
        self.values = {}
        self.image = None

    def config(self, **values):
        self.values.update(values)


class Root:
    def __init__(self):
        self.scheduled = []
        self.cancelled = []

    def after(self, delay, callback):
        self.scheduled.append((delay, callback))
        return "callback-" + str(len(self.scheduled))

    def after_cancel(self, identifier):
        self.cancelled.append(identifier)


class Clock:
    def __init__(self, now):
        self.now = now

    def read(self):
        return self.now


class FakeSerial:
    def __init__(self, incoming=b"", partial_write=False):
        self.incoming = incoming
        self.partial_write = partial_write
        self.is_open = True
        self.events = []

    @property
    def in_waiting(self):
        return len(self.incoming)

    def read(self, count):
        data, self.incoming = self.incoming[:count], self.incoming[count:]
        return data

    def write(self, data):
        self.events.append(("write", data))
        return len(data) - 1 if self.partial_write else len(data)

    def close(self):
        self.events.append(("close", None))
        self.is_open = False


class Camera:
    def __init__(self, clock, delay=0.01, valid=True):
        self.clock = clock
        self.delay = delay
        self.valid = valid
        self.released = False

    def read(self):
        self.clock.now += self.delay
        return self.valid, SimpleNamespace(shape=(480, 640, 3))

    def release(self):
        self.released = True


class Mesh:
    def __init__(self, clock, delay=0.01, face=True):
        self.clock, self.delay, self.face = clock, delay, face

    def process(self, frame):
        self.clock.now += self.delay
        if not self.face:
            return SimpleNamespace(multi_face_landmarks=None)
        # These normalized points yield EAR 0.30 in a 640x480 image.
        points = [SimpleNamespace(x=0.0, y=0.0) for _ in range(478)]
        for indexes, shift in ((application.LEFT_EYE, 0.0), (application.RIGHT_EYE, 0.4)):
            positions = ((0.1, 0.2), (0.12, 0.18), (0.18, 0.18),
                         (0.2, 0.2), (0.18, 0.22), (0.12, 0.22))
            for index, (x, y) in zip(indexes, positions):
                points[index] = SimpleNamespace(x=x + shift, y=y)
        return SimpleNamespace(multi_face_landmarks=[SimpleNamespace(landmark=points)])


FAKE_CV = SimpleNamespace(
    COLOR_BGR2RGB=1, FONT_HERSHEY_SIMPLEX=0,
    flip=lambda frame, direction: frame,
    cvtColor=lambda frame, conversion: frame,
    circle=lambda *args: None,
    putText=lambda *args: None,
    resize=lambda frame, size: frame,
)


def ready_controller():
    session = ControllerSession()
    session.begin(0.0)
    session.feed_line("READY,VIGIL,1", 0.0)
    for step in range(11):
        now = step / 5.0
        command = session.next_command(now, "A", None)
        if command is not None:
            session.sent(command, now)
            session.feed_line("ACK,A,0", now)
    return session


def make_app():
    app = application.VigilApp.__new__(application.VigilApp)
    app.root = Root()
    app.controller = ready_controller()
    app.machine = EyeStateMachine()
    app.machine.update(0.30, 1.0)
    app.decision = app.machine.update(0.30, 1.3)
    app.last_observation_at = 2.9
    app.running = True
    app.closing = False
    app.camera_after = "old-camera-callback"
    app.service_after = None
    app.serial_conn = None
    app.serial_rx = ""
    app.last_beep_at = -10.0
    app.photo = None
    app.cap = None
    app._show_decision = lambda: None  # Only decorative widget updates are bypassed.
    for name in ("video", "description", "connect_button", "serial_status",
                 "controller_detail", "history_label"):
        setattr(app, name, Widget())
    return app


class ApplicationCallbackTests(unittest.TestCase):
    def run_camera(self, app, clock):
        with ExitStack() as stack:
            stack.enter_context(patch.object(application.time, "monotonic", clock.read))
            stack.enter_context(patch.object(application, "cv2", FAKE_CV, create=True))
            stack.enter_context(patch.object(application, "Image", SimpleNamespace(fromarray=lambda frame: frame), create=True))
            stack.enter_context(patch.object(application, "ImageTk", SimpleNamespace(PhotoImage=lambda **kwargs: object()), create=True))
            stack.enter_context(patch("builtins.print"))
            app.process_frame()

    def test_slow_camera_read_is_not_treated_as_fresh(self):
        clock = Clock(3.0)
        app = make_app()
        app.cap, app.mesh = Camera(clock, delay=0.6), Mesh(clock)
        self.run_camera(app, clock)
        self.assertEqual((app.decision.state, app.decision.command), ("STALE FRAME", "A"))
        self.assertIsNone(app.last_observation_at)
        self.assertFalse(app.machine.armed)

    def test_slow_inference_is_not_treated_as_fresh(self):
        clock = Clock(3.0)
        app = make_app()
        app.cap, app.mesh = Camera(clock), Mesh(clock, delay=0.6)
        self.run_camera(app, clock)
        self.assertEqual((app.decision.state, app.decision.command), ("STALE FRAME", "A"))
        self.assertIsNone(app.last_observation_at)

    def test_observation_gap_revokes_arming_before_accepting_new_frame(self):
        clock = Clock(3.0)
        app = make_app()
        app.last_observation_at = 2.0
        app.cap, app.mesh = Camera(clock), Mesh(clock)
        self.run_camera(app, clock)
        self.assertEqual((app.decision.state, app.decision.command), ("VERIFYING", "A"))
        self.assertFalse(app.machine.armed)
        self.assertEqual(app.last_observation_at, 3.0)

    def test_regular_fresh_open_frame_preserves_normal_operation(self):
        clock = Clock(3.0)
        app = make_app()
        app.cap, app.mesh = Camera(clock), Mesh(clock)
        self.run_camera(app, clock)
        self.assertEqual((app.decision.state, app.decision.command), ("AWAKE", "N"))
        self.assertAlmostEqual(app.decision.ear, 0.3)
        self.assertEqual(app.last_observation_at, 3.0)
        self.assertEqual(app.root.scheduled[-1][0], 20)

    def test_camera_failure_and_no_face_revoke_motion(self):
        for valid, face, expected in ((False, True, "CAMERA ERROR"), (True, False, "NO FACE")):
            with self.subTest(expected=expected):
                clock = Clock(3.0)
                app = make_app()
                app.cap, app.mesh = Camera(clock, valid=valid), Mesh(clock, face=face)
                self.run_camera(app, clock)
                self.assertEqual((app.decision.state, app.decision.command), (expected, "A"))
                self.assertFalse(app.machine.armed)

    def test_stop_camera_sends_stop_and_releases_capture(self):
        app = make_app()
        connection = FakeSerial()
        capture = Camera(Clock(3.0))
        app.serial_conn, app.cap = connection, capture
        app.stop_camera()
        self.assertIn(("write", b"A\n"), connection.events)
        self.assertTrue(capture.released)
        self.assertIsNone(app.cap)
        self.assertIsNone(app.last_observation_at)
        self.assertFalse(app.running)
        self.assertFalse(app.machine.armed)
        self.assertIn("old-camera-callback", app.root.cancelled)

    def test_ack_loss_attempts_stop_then_closes_and_latches_fault(self):
        app = make_app()
        connection = FakeSerial()
        app.serial_conn = connection
        app.last_observation_at = 2.81
        app._service_serial(2.81)
        self.assertEqual(connection.events, [("write", b"A\n"), ("close", None)])
        self.assertIsNone(app.serial_conn)
        self.assertEqual(app.controller.state, "FAULT")
        self.assertFalse(app.machine.armed)

    def test_partial_serial_write_attempts_stop_then_disconnects(self):
        app = make_app()
        connection = FakeSerial(partial_write=True)
        app.serial_conn = connection
        app.last_observation_at = 2.1
        app._service_serial(2.1)
        self.assertEqual(connection.events,
                         [("write", b"N\n"), ("write", b"A\n"), ("close", None)])
        self.assertIsNone(app.serial_conn)
        self.assertEqual(app.controller.state, "FAULT")

    def test_controller_reset_revokes_motion_and_starts_new_handshake(self):
        app = make_app()
        connection = FakeSerial(b"READY,VIGIL,1\n")
        app.serial_conn = connection
        app.last_observation_at = 2.19
        app._service_serial(2.2)
        self.assertEqual(app.controller.state, "CONNECTING")
        self.assertEqual(connection.events, [("write", b"A\n")])
        self.assertIsNone(app.last_observation_at)
        self.assertFalse(app.machine.armed)

    def test_controller_error_stops_and_disconnects(self):
        app = make_app()
        connection = FakeSerial(b"ERR,COMMAND\n")
        app.serial_conn = connection
        app._service_serial(2.2)
        self.assertEqual(connection.events, [("write", b"A\n"), ("close", None)])
        self.assertEqual(app.controller.state, "FAULT")
        self.assertFalse(app.machine.armed)


if __name__ == "__main__":
    unittest.main(verbosity=2)
