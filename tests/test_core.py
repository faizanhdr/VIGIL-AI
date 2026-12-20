"""Behavioral tests using synthetic EAR values and a simulated monotonic clock.

These check control policy and protocol handling, not face-model accuracy,
webcam reliability, operating-system serial timing, or a physical motor.
"""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from vigil_core import ControllerSession, EyeStateMachine


def armed_detector():
    detector = EyeStateMachine()
    detector.update(0.30, 0.0)
    decision = detector.update(0.30, 0.3)
    if decision.command != "N":
        raise AssertionError("open-eye confirmation did not arm the detector")
    return detector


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
    if session.state != "READY":
        raise AssertionError("fresh stop acknowledgements did not complete handshake")
    return session


class EyePolicyTests(unittest.TestCase):
    def test_startup_closed_eyes_never_start_motion(self):
        detector = EyeStateMachine()
        for now in (0.0, 0.2, 0.5, 1.0, 1.5, 2.0):
            self.assertEqual(detector.update(0.05, now).command, "A")

    def test_startup_requires_open_confirmation(self):
        detector = EyeStateMachine()
        self.assertEqual(detector.update(0.30, 0.0).command, "A")
        self.assertEqual(detector.update(0.30, 0.299).command, "A")
        self.assertEqual(detector.update(0.30, 0.3).command, "N")

    def test_brief_blink_does_not_stop_or_slow(self):
        detector = armed_detector()
        self.assertEqual(detector.update(0.05, 1.0).command, "N")
        self.assertEqual(detector.update(0.05, 1.2).command, "N")
        decision = detector.update(0.30, 1.25)
        self.assertEqual((decision.state, decision.command, decision.blink_count),
                         ("AWAKE", "N", 1))

    def test_warning_then_alarm_at_duration_thresholds(self):
        detector = armed_detector()
        detector.update(0.05, 1.0)
        self.assertEqual(detector.update(0.05, 1.499).command, "N")
        decision = detector.update(0.05, 1.5)
        self.assertEqual((decision.state, decision.command), ("DROWSY", "W"))
        self.assertEqual(detector.update(0.05, 2.499).command, "W")
        decision = detector.update(0.05, 2.5)
        self.assertEqual((decision.state, decision.command), ("ALARM", "A"))

    def test_alarm_recovery_requires_open_confirmation(self):
        detector = armed_detector()
        detector.update(0.05, 1.0)
        detector.update(0.05, 2.5)
        self.assertEqual(detector.update(0.30, 3.0).command, "A")
        self.assertEqual(detector.update(0.30, 3.299).command, "A")
        self.assertEqual(detector.update(0.30, 3.3).command, "N")

    def test_no_face_revokes_motion_and_closed_reappearance_cannot_restart(self):
        detector = armed_detector()
        self.assertEqual(detector.update(None, 1.0).command, "A")
        for now in (1.1, 1.2, 1.6, 2.2, 2.7):
            self.assertEqual(detector.update(0.05, now).command, "A")
        self.assertEqual(detector.update(0.30, 3.0).command, "A")
        self.assertEqual(detector.update(0.30, 3.3).command, "N")

    def test_interrupted_open_confirmation_restarts_timer(self):
        detector = EyeStateMachine()
        detector.update(0.30, 0.0)
        detector.update(None, 0.2)
        self.assertEqual(detector.update(0.30, 0.3).command, "A")
        self.assertEqual(detector.update(0.30, 0.599).command, "A")
        self.assertEqual(detector.update(0.30, 0.6).command, "N")

    def test_invalid_measurements_revoke_motion(self):
        for ear in (float("nan"), float("inf"), -0.1):
            with self.subTest(ear=ear):
                detector = armed_detector()
                decision = detector.update(ear, 1.0)
                self.assertEqual((decision.state, decision.command), ("CAMERA ERROR", "A"))
                self.assertEqual(detector.update(0.30, 1.1).command, "A")

    def test_stale_and_controller_fault_invalidation_require_rearming(self):
        for reason in ("STALE FRAME", "CAMERA ERROR", "CONTROLLER FAULT", "STOPPED"):
            with self.subTest(reason=reason):
                detector = armed_detector()
                self.assertEqual(detector.invalidate(reason).command, "A")
                self.assertEqual(detector.update(0.05, 1.0).command, "A")
                self.assertEqual(detector.update(0.30, 2.0).command, "A")
                self.assertEqual(detector.update(0.30, 2.3).command, "N")

    def test_noise_and_long_closures_are_not_counted_as_blinks(self):
        detector = armed_detector()
        detector.update(0.05, 1.0)
        self.assertEqual(detector.update(0.30, 1.01).blink_count, 0)
        detector.update(0.05, 2.0)
        detector.update(0.05, 2.6)
        self.assertEqual(detector.update(0.30, 2.7).blink_count, 0)


class ControllerProtocolTests(unittest.TestCase):
    def test_unrecognized_firmware_cannot_enable_motion(self):
        session = ControllerSession()
        session.begin(0.0)
        session.feed_line("Arduino UNO is working", 0.1)
        session.feed_line("ACK,A,0", 0.2)
        for now in (0.3, 1.0, 2.0, 5.9):
            command = session.next_command(now, "N", now)
            self.assertEqual(command, "A")
            session.sent(command, now)
        self.assertIsNone(session.next_command(6.0, "N", 6.0))
        self.assertEqual(session.state, "FAULT")

    def test_ready_banner_without_stop_ack_does_not_enable_motion(self):
        session = ControllerSession()
        session.begin(0.0)
        session.feed_line("READY,VIGIL,1", 0.1)
        self.assertEqual(session.next_command(2.1, "N", 2.1), "A")
        self.assertEqual(session.state, "CONNECTING")

    def test_complete_handshake_and_open_eye_request_enable_motion(self):
        session = ready_controller()
        self.assertEqual(session.next_command(2.01, "N", 2.01), "N")

    def test_boot_settling_does_not_enable_motion_early(self):
        session = ControllerSession()
        session.begin(0.0)
        session.feed_line("READY,VIGIL,1", 0.0)
        session.sent("A", 1.8)
        session.feed_line("ACK,A,0", 1.8)
        self.assertIsNone(session.next_command(1.9, "N", 1.9))
        self.assertEqual(session.state, "CONNECTING")
        self.assertEqual(session.next_command(2.0, "N", 2.0), "N")

    def test_motion_requires_recent_observation(self):
        session = ready_controller()
        command = session.next_command(2.05, "N", 2.05)
        self.assertEqual(command, "N")
        session.sent(command, 2.05)
        session.feed_line("ACK,N,180", 2.05)
        self.assertEqual(session.next_command(2.55, "N", 2.05), "N")
        self.assertEqual(session.next_command(2.5501, "N", 2.05), "A")

    def test_missing_or_future_observation_requests_stop(self):
        for observation in (None, 3.0, float("nan")):
            with self.subTest(observation=observation):
                session = ready_controller()
                session.sent("N", 2.01)
                self.assertEqual(session.next_command(2.02, "N", observation), "A")

    def test_heartbeat_repeats_and_state_change_sends_immediately(self):
        session = ready_controller()
        session.sent("N", 2.01)
        self.assertIsNone(session.next_command(2.11, "N", 2.11))
        self.assertEqual(session.next_command(2.21, "N", 2.21), "N")
        session.sent("N", 2.21)
        self.assertEqual(session.next_command(2.22, "W", 2.22), "W")

    def test_lost_acknowledgements_latch_fault(self):
        session = ready_controller()
        self.assertIsNone(session.next_command(2.801, "N", 2.801))
        self.assertEqual(session.state, "FAULT")
        self.assertEqual(session.feed_line("ACK,N,180", 2.9), "IGNORED")
        self.assertIsNone(session.next_command(3.0, "N", 3.0))

    def test_wrong_pwm_and_malformed_ack_do_not_refresh_session(self):
        session = ready_controller()
        for line in ("ACK,N,90", "ACK,W,180", "ACK,X,0", "ACK,A,garbage", "ACK,A"):
            with self.subTest(line=line):
                self.assertEqual(session.feed_line(line, 2.7), "IGNORED")
                self.assertEqual(session.last_ack_at, 2.0)
        session.next_command(2.801, "N", 2.801)
        self.assertEqual(session.state, "FAULT")

    def test_board_reset_requires_new_handshake(self):
        session = ready_controller()
        self.assertEqual(session.feed_line("READY,VIGIL,1", 2.2), "RESET")
        self.assertEqual(session.state, "CONNECTING")
        self.assertEqual(session.next_command(2.21, "N", 2.21), "A")

    def test_watchdog_notice_is_tolerated_only_during_boot(self):
        boot = ControllerSession()
        boot.begin(0.0)
        self.assertEqual(boot.feed_line("TIMEOUT,A,0", 1.0), "BOOT_TIMEOUT")
        self.assertEqual(boot.state, "CONNECTING")
        ready = ready_controller()
        self.assertEqual(ready.feed_line("TIMEOUT,A,0", 2.2), "TIMEOUT")
        self.assertEqual(ready.state, "FAULT")

    def test_acknowledged_display_requires_latest_command(self):
        session = ready_controller()
        self.assertTrue(session.acknowledged(2.01))
        session.sent("N", 2.02)
        self.assertFalse(session.acknowledged(2.03))
        session.feed_line("ACK,N,180", 2.04)
        self.assertTrue(session.acknowledged(2.05))
        self.assertFalse(session.acknowledged(3.0))


if __name__ == "__main__":
    unittest.main(verbosity=2)
