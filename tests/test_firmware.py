"""Run the actual .ino in a host C++ harness with simulated pins/serial/time.

Requires g++; skips explicitly if it is unavailable. This does not compile
for the AVR target and does not validate an actual Arduino or motor circuit.
The temporary executable is created outside the project and removed afterward.
"""
import pathlib
import shutil
import subprocess
import tempfile
import unittest


class FirmwareHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which("g++")
        if compiler is None:
            raise unittest.SkipTest("g++ unavailable; host firmware tests not run")
        cls.temp = tempfile.TemporaryDirectory(prefix="vigil_firmware_test_")
        cls.addClassCleanup(cls.temp.cleanup)
        tests = pathlib.Path(__file__).resolve().parent
        cls.executable = pathlib.Path(cls.temp.name) / "firmware_host_test"
        result = subprocess.run(
            [compiler, "-std=c++17", "-Wall", "-Wextra", "-pedantic",
             "-I", str(tests / "arduino_stub"),
             str(tests / "firmware_host_test.cpp"),
             "-o", str(cls.executable)],
            capture_output=True, text=True, timeout=30,
        )
        if result.returncode:
            raise AssertionError("Host harness compilation failed:\n" + result.stderr)

    def run_case(self, name):
        result = subprocess.run(
            [str(self.executable), name], capture_output=True, text=True, timeout=5
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), "PASS " + name)

    def test_boot_is_stopped(self):
        self.run_case("boot")

    def test_commands_outputs_and_acknowledgements(self):
        self.run_case("commands")

    def test_only_complete_lines_execute(self):
        self.run_case("complete_frames")

    def test_malformed_frames_stop(self):
        self.run_case("malformed_frames")

    def test_bad_byte_stops_before_newline(self):
        self.run_case("reject_immediately")

    def test_timeout_and_rearming(self):
        self.run_case("timeout")

    def test_periodic_heartbeats_keep_motion_alive(self):
        self.run_case("heartbeat")

    def test_invalid_data_does_not_refresh_watchdog(self):
        self.run_case("invalid_no_refresh")

    def test_timeout_discards_partial_old_command(self):
        self.run_case("partial_timeout")

    def test_unsigned_32_bit_clock_wrap(self):
        self.run_case("clock_rollover")

    def test_serial_backlog_is_bounded(self):
        self.run_case("bounded_backlog")


if __name__ == "__main__":
    unittest.main(verbosity=2)
