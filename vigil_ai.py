"""VIGIL AI webcam application for the supplied Arduino UNO/Nano firmware.

Use Python 3.12 and the package versions in requirements.txt. This application
sends refreshed N/W/A commands only while webcam observations are fresh.
It is a classroom demonstration, not a road-vehicle controller.
"""

import math
import os
import sys
import threading
import time
from datetime import datetime
import tkinter as tk
from tkinter import ttk, messagebox

from vigil_core import (
    BAUD, DEFAULT_ALARM_DELAY, FRAME_FRESH_SECONDS,
    ControllerSession, EyeStateMachine,
)

CAMERA_INDEX = 0
LEFT_EYE = [33, 160, 158, 133, 153, 144]
RIGHT_EYE = [362, 385, 387, 263, 373, 380]


def load_runtime():
    """Report dependency problems without attempting installation at startup."""
    global cv2, Image, ImageTk, face_mesh, serial, list_ports
    try:
        import cv2
        from PIL import Image, ImageTk
        import mediapipe as mp
    except (ImportError, OSError) as exc:
        raise RuntimeError(
            "A required camera/AI package could not load. Use the Python 3.12 "
            "environment and requirements.txt instructions in README.md.\n\n"
            + str(exc)
        ) from exc
    solutions = getattr(mp, "solutions", None)
    if solutions is None or not hasattr(solutions, "face_mesh"):
        raise RuntimeError(
            "This application requires MediaPipe 0.10.21 with its public "
            "solutions.face_mesh API. Follow README.md to create the supplied "
            "environment; the installed MediaPipe version does not provide that API."
        )
    face_mesh = solutions.face_mesh
    try:
        import serial
        from serial.tools import list_ports
    except ImportError:
        serial = None
        list_ports = None


def distance(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def eye_aspect_ratio(landmarks, indexes, width, height):
    points = [(landmarks[i].x * width, landmarks[i].y * height) for i in indexes]
    horizontal = distance(points[0], points[3])
    if horizontal <= 1e-6:
        return None
    value = (distance(points[1], points[5]) + distance(points[2], points[4])) / (2 * horizontal)
    return value if math.isfinite(value) else None


class VigilApp:
    def __init__(self, root):
        self.root = root
        self.root.title("VIGIL AI - Drowsiness Detection")
        self.root.geometry("1120x820")
        self.root.minsize(1000, 760)
        self.root.configure(bg="#070B14")
        self.cap = None
        self.running = False
        self.closing = False
        self.camera_after = None
        self.service_after = None
        self.serial_conn = None
        self.serial_rx = ""
        self.controller = ControllerSession()
        self.machine = EyeStateMachine()
        self.decision = self.machine.invalidate("WAITING")
        self.last_observation_at = None
        self.photo = None
        self.alert_history = []
        self.beep_busy = threading.Event()
        self.last_beep_at = -10.0
        self.mesh = face_mesh.FaceMesh(
            max_num_faces=1,
            refine_landmarks=True,
            min_detection_confidence=0.5,
            min_tracking_confidence=0.5,
        )
        self.build_interface()
        self.refresh_ports()
        self._show_decision()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.service_after = self.root.after(50, self.service_tick)

    def build_interface(self):

        title = tk.Label(
            self.root,
            text="VIGIL AI",
            font=("Segoe UI", 25, "bold"),
            fg="#00F0FF",
            bg="#070B14"
        )
        title.pack(pady=15)

        # Serial controls

        serial_frame = tk.Frame(
            self.root,
            bg="#0E1525"
        )
        serial_frame.pack(fill="x", padx=20, pady=10)

        tk.Label(
            serial_frame,
            text="ARDUINO UNO / NANO",
            fg="white",
            bg="#0E1525"
        ).pack(side="left", padx=10, pady=12)

        self.port_var = tk.StringVar()

        self.port_box = ttk.Combobox(
            serial_frame,
            textvariable=self.port_var,
            width=12,
            state="readonly"
        )
        self.port_box.pack(side="left", padx=5)

        tk.Button(
            serial_frame,
            text="Refresh Ports",
            command=self.refresh_ports
        ).pack(side="left", padx=5)

        self.connect_button = tk.Button(
            serial_frame,
            text="Connect Board",
            command=self.toggle_serial,
            bg="#00F0FF"
        )
        self.connect_button.pack(side="left", padx=5)

        self.serial_status = tk.Label(
            serial_frame,
            text="Not connected",
            fg="orange",
            bg="#0E1525"
        )
        self.serial_status.pack(side="left", padx=15)

        self.controller_detail = tk.Label(
            self.root,
            text="No controller confirmation. Camera monitoring can run independently.",
            fg="#A8B6CE", bg="#070B14", wraplength=1050, justify="left"
        )
        self.controller_detail.pack(fill="x", padx=25)

        # Main content

        body = tk.Frame(
            self.root,
            bg="#070B14"
        )
        body.pack(fill="both", expand=True, padx=20, pady=10)

        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2)
        body.rowconfigure(0, weight=1)

        # Camera

        camera_frame = tk.Frame(
            body,
            bg="#0E1525"
        )
        camera_frame.grid(
            row=0,
            column=0,
            sticky="nsew",
            padx=(0, 10)
        )

        tk.Label(
            camera_frame,
            text="LIVE CAMERA FEED",
            fg="#00F0FF",
            bg="#0E1525",
            font=("Segoe UI", 12, "bold")
        ).pack(pady=10)

        self.video = tk.Label(
            camera_frame,
            text="Camera stopped",
            fg="white",
            bg="#04070E",
            font=("Segoe UI", 15)
        )
        self.video.pack(
            fill="both",
            expand=True,
            padx=10,
            pady=10
        )

        camera_buttons = tk.Frame(
            camera_frame,
            bg="#0E1525"
        )
        camera_buttons.pack(pady=10)

        tk.Button(
            camera_buttons,
            text="Start Camera",
            command=self.start_camera,
            bg="#00F0FF",
            width=15
        ).pack(side="left", padx=5)

        tk.Button(
            camera_buttons,
            text="Stop Camera",
            command=self.stop_camera,
            width=15
        ).pack(side="left", padx=5)

        # Status panel

        status_frame = tk.Frame(
            body,
            bg="#0E1525"
        )
        status_frame.grid(
            row=0,
            column=1,
            sticky="nsew"
        )

        tk.Label(
            status_frame,
            text="DRIVER STATUS",
            fg="#00F0FF",
            bg="#0E1525",
            font=("Segoe UI", 14, "bold")
        ).pack(pady=15)

        self.state_label = tk.Label(
            status_frame,
            text="WAITING",
            fg="white",
            bg="#102033",
            font=("Segoe UI", 22, "bold"),
            width=18,
            pady=15
        )
        self.state_label.pack(padx=10, pady=10)

        self.description = tk.Label(
            status_frame,
            text="Start the camera to begin monitoring.",
            fg="white",
            bg="#0E1525",
            wraplength=300,
            font=("Segoe UI", 10)
        )
        self.description.pack(pady=10)

        self.ear_label = tk.Label(
            status_frame,
            text="EAR: --",
            fg="white",
            bg="#0E1525",
            font=("Consolas", 13)
        )
        self.ear_label.pack(pady=10)

        self.blink_label = tk.Label(
            status_frame,
            text="BLINKS: 0",
            fg="white",
            bg="#0E1525",
            font=("Consolas", 13)
        )
        self.blink_label.pack(pady=10)

        self.duration_label = tk.Label(
            status_frame, text="CLOSURE: 0.00 s", fg="white",
            bg="#0E1525", font=("Consolas", 11)
        )
        self.duration_label.pack(pady=4)

        # Alarm settings

        tk.Label(
            status_frame,
            text="ALARM DELAY",
            fg="white",
            bg="#0E1525"
        ).pack(pady=(20, 5))

        self.delay_label = tk.Label(
            status_frame,
            text="1.5 seconds",
            fg="#00F0FF",
            bg="#0E1525"
        )
        self.delay_label.pack()

        self.delay_slider = tk.Scale(
            status_frame,
            from_=0.6,
            to=3.5,
            resolution=0.1,
            orient="horizontal",
            command=self.change_delay,
            bg="#0E1525",
            fg="white",
            highlightthickness=0
        )
        self.delay_slider.set(DEFAULT_ALARM_DELAY)
        self.delay_slider.pack(fill="x", padx=15)

        # Alert history

        tk.Label(
            status_frame,
            text="RECENT ALERTS",
            fg="#00F0FF",
            bg="#0E1525",
            font=("Segoe UI", 11, "bold")
        ).pack(pady=(20, 5))

        self.history_label = tk.Label(
            status_frame,
            text="No alerts recorded.",
            fg="white",
            bg="#0E1525",
            justify="left",
            wraplength=300
        )
        self.history_label.pack(padx=10, pady=5)

        tk.Label(
            self.root,
            text="Classroom prototype · Controller acknowledgements do not measure motor speed or stopping",
            fg="orange",
            bg="#070B14"
        ).pack(pady=8)

    # ---------------- SERIAL CONTROLLER ----------------

    def refresh_ports(self):
        if list_ports is None:
            self.serial_status.config(text="pyserial unavailable", fg="orange")
            return
        try:
            ports = [port.device for port in list_ports.comports()]
        except Exception as exc:
            self.serial_status.config(text="Port scan failed", fg="red")
            self.controller_detail.config(text=str(exc))
            return
        selected = self.port_var.get()
        self.port_box["values"] = ports
        self.port_var.set(selected if selected in ports else (ports[0] if ports else ""))

    def toggle_serial(self):
        if self.serial_conn is not None:
            self.disconnect_serial("Controller disconnected. Stop was requested.")
            return
        if serial is None:
            messagebox.showerror("Missing package", "Install the supplied requirements.txt in your Python 3.12 environment, then restart.")
            return
        port = self.port_var.get()
        if not port:
            messagebox.showwarning("Select port", "Select the Arduino UNO or Nano COM port.")
            return
        self.last_observation_at = None
        self.decision = self.machine.invalidate("WAITING")
        self._show_decision()
        try:
            # timeout=0 keeps reads nonblocking; writes have a short bound.
            self.serial_conn = serial.Serial(port, BAUD, timeout=0, write_timeout=0.1)
            # Do not flush here: a fast-resetting board may already have sent
            # its one-time READY line. The handshake also needs fresh A ACKs.
            self.serial_rx = ""
            self.controller.begin(time.monotonic())
            self.connect_button.config(text="Cancel Connection")
            self.serial_status.config(text="Checking firmware...", fg="orange")
            self.controller_detail.config(text="Waiting for the VIGIL firmware identity and STOP acknowledgement.")
            # service_tick handles the two-second reset interval without sleep.
            self._service_serial(time.monotonic())
        except Exception as exc:
            self.disconnect_serial("Could not open controller: " + str(exc), fault=True)

    def _write_command(self, command, now):
        payload = (command + "\n").encode("ascii")
        if self.serial_conn.write(payload) != len(payload):
            raise OSError("Serial command was only partly written.")
        self.controller.sent(command, now)

    def _stop_wire_best_effort(self):
        if self.serial_conn is not None:
            try:
                if self.serial_conn.is_open:
                    self._write_command("A", time.monotonic())
            except Exception:
                # A broken link cannot deliver a stop; firmware timeout is the fallback.
                pass

    def disconnect_serial(self, reason="Controller disconnected.", fault=False):
        self._stop_wire_best_effort()
        connection, self.serial_conn = self.serial_conn, None
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass
        self.serial_rx = ""
        self.controller = ControllerSession()
        if fault:
            self.controller.fail(reason)
        self.last_observation_at = None
        self.decision = self.machine.invalidate("CONTROLLER FAULT" if fault else "WAITING")
        self._show_decision()
        self.connect_button.config(text="Reconnect Board" if fault else "Connect Board")
        self.serial_status.config(text="Fault - reconnect" if fault else "Not connected", fg="red" if fault else "orange")
        self.controller_detail.config(text=reason + " Motor motion is not measured by this application.")

    def _service_serial(self, now):
        if self.serial_conn is None:
            return
        try:
            if not self.serial_conn.is_open:
                raise OSError("Serial port closed unexpectedly.")
            waiting = self.serial_conn.in_waiting
            if waiting:
                self.serial_rx += self.serial_conn.read(min(waiting, 512)).decode("ascii", errors="replace")
            if len(self.serial_rx) > 2048:
                raise OSError("Unexpected serial data. Check the selected board and firmware.")
            # Bound work per GUI tick, including chatter from an incorrect sketch.
            for _ in range(20):
                if "\n" not in self.serial_rx:
                    break
                line, self.serial_rx = self.serial_rx.split("\n", 1)
                event = self.controller.feed_line(line, now)
                if event == "RESET":
                    self.last_observation_at = None
                    self.decision = self.machine.invalidate("WAITING")
                    self._show_decision()
            command = self.controller.next_command(
                now, self.decision.command, self.last_observation_at
            )
            if self.controller.state == "FAULT":
                self.disconnect_serial(self.controller.fault_reason, fault=True)
                return
            if command is not None:
                self._write_command(command, now)
            if self.controller.state == "READY":
                self.connect_button.config(text="Disconnect Board")
                if self.controller.acknowledged(now):
                    labels = {"N": "NORMAL", "W": "SLOW", "A": "STOP"}
                    confirmed = labels[self.controller.ack_command]
                    self.serial_status.config(text="Firmware confirmed", fg="#00F0FF")
                    self.controller_detail.config(
                        text=f"Controller acknowledged {confirmed} (PWM {self.controller.ack_pwm}/255). "
                             "This confirms the command, not actual motor speed or physical stopping."
                    )
                else:
                    self.serial_status.config(text="Awaiting acknowledgement", fg="orange")
                    self.controller_detail.config(text="Command sent; waiting for a fresh matching controller acknowledgement.")
            else:
                self.serial_status.config(text="Checking firmware...", fg="orange")
        except Exception as exc:
            self.disconnect_serial("Serial connection failed: " + str(exc), fault=True)

    def service_tick(self):
        self.service_after = None
        if self.closing:
            return
        now = time.monotonic()
        if (self.running and self.last_observation_at is not None
                and now - self.last_observation_at > FRAME_FRESH_SECONDS):
            self.last_observation_at = None
            self.decision = self.machine.invalidate("STALE FRAME")
            self._show_decision()
        self._service_serial(now)
        self.service_after = self.root.after(50, self.service_tick)

    # ---------------- STATUS AND ALARM ----------------

    def change_delay(self, value):
        self.machine.set_alarm_delay(value)
        self.delay_label.config(text=f"{self.machine.alarm_delay:.1f} seconds")

    def _show_decision(self):
        decision = self.decision
        self.state_label.config(text=decision.state)
        self.description.config(text=decision.description)
        if decision.state == "AWAKE":
            colors = ("#12452C", "#00FF80")
        elif decision.state in ("DROWSY", "BLINKING", "VERIFYING"):
            colors = ("#59400A", "#FFB800")
        elif decision.state in ("ALARM", "NO FACE", "CAMERA ERROR", "STALE FRAME", "CONTROLLER FAULT"):
            colors = ("#591020", "#FF405F")
        else:
            colors = ("#102033", "white")
        self.state_label.config(bg=colors[0], fg=colors[1])
        self.ear_label.config(text=f"EAR: {decision.ear:.3f}" if decision.ear is not None else "EAR: --")
        self.blink_label.config(text=f"BLINKS: {decision.blink_count}")
        self.duration_label.config(text=f"CLOSURE: {decision.closed_seconds:.2f} s")

    def beep(self):
        if self.beep_busy.is_set():
            return
        if os.name != "nt":
            self.root.bell()
            return
        self.beep_busy.set()

        def play_sound():
            try:
                import winsound
                for _ in range(3):
                    if self.closing:
                        break
                    winsound.Beep(1000, 200)
                    winsound.Beep(700, 200)
            except Exception as exc:
                print("Alarm sound unavailable:", exc)
            finally:
                self.beep_busy.clear()

        threading.Thread(target=play_sound, daemon=True).start()

    def record_alert(self):
        stamp = datetime.now().strftime("%H:%M:%S")
        self.alert_history.insert(0, f"{stamp} - Sustained eye closure")
        self.alert_history = self.alert_history[:3]
        self.history_label.config(text="\n".join(self.alert_history))

    # ---------------- CAMERA ----------------

    def start_camera(self):
        if self.running:
            return
        self.last_observation_at = None
        self.decision = self.machine.invalidate("WAITING")
        self._show_decision()
        self._stop_wire_best_effort()
        backends = [cv2.CAP_DSHOW, cv2.CAP_MSMF] if os.name == "nt" else [cv2.CAP_ANY]
        for backend in backends:
            self.cap = cv2.VideoCapture(CAMERA_INDEX, backend)
            if self.cap.isOpened():
                break
            self.cap.release()
            self.cap = None
        if self.cap is None:
            self.decision = self.machine.invalidate("CAMERA ERROR")
            self._show_decision()
            messagebox.showerror("Camera error", "Could not open the webcam. Close other camera applications and try again.")
            return
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        self.running = True
        self.camera_after = self.root.after(0, self.process_frame)

    def stop_camera(self):
        self.running = False
        if self.camera_after is not None:
            try:
                self.root.after_cancel(self.camera_after)
            except tk.TclError:
                pass
            self.camera_after = None
        self.last_observation_at = None
        self.decision = self.machine.invalidate("STOPPED")
        self._stop_wire_best_effort()
        if self.cap is not None:
            self.cap.release()
            self.cap = None
        self.photo = None
        self.video.config(image="", text="Camera stopped")
        self.video.image = None
        self._show_decision()

    def process_frame(self):
        self.camera_after = None
        if not self.running or self.cap is None or self.closing:
            return
        try:
            # Include a potentially blocking camera read in the freshness
            # budget, and do not count an unobserved gap toward a timer.
            captured_at = time.monotonic()
            if (self.last_observation_at is not None
                    and captured_at - self.last_observation_at > FRAME_FRESH_SECONDS):
                self.last_observation_at = None
                self.decision = self.machine.invalidate("STALE FRAME")
            ok, frame = self.cap.read()
            if not ok:
                raise RuntimeError("Webcam did not return a frame.")
            frame = cv2.flip(frame, 1)
            height, width = frame.shape[:2]
            result = self.mesh.process(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            processed_at = time.monotonic()
            previous_state = self.decision.state
            ear = None
            if result.multi_face_landmarks:
                landmarks = result.multi_face_landmarks[0].landmark
                left = eye_aspect_ratio(landmarks, LEFT_EYE, width, height)
                right = eye_aspect_ratio(landmarks, RIGHT_EYE, width, height)
                if left is not None and right is not None:
                    ear = (left + right) / 2
                for index in LEFT_EYE + RIGHT_EYE:
                    point = landmarks[index]
                    cv2.circle(frame, (int(point.x * width), int(point.y * height)), 2, (0, 240, 255), -1)
            # Timestamp the camera sample, not the end of a potentially slow inference.
            if processed_at - captured_at > FRAME_FRESH_SECONDS:
                self.last_observation_at = None
                self.decision = self.machine.invalidate("STALE FRAME")
            else:
                self.last_observation_at = captured_at
                self.decision = self.machine.update(ear, captured_at)
            self._show_decision()
            if self.decision.state == "ALARM":
                if previous_state != "ALARM":
                    self.record_alert()
                if processed_at - self.last_beep_at >= 2.0:
                    self.beep()
                    self.last_beep_at = processed_at
            color = (0, 255, 80) if self.decision.state == "AWAKE" else (0, 180, 255)
            if self.decision.command == "A":
                color = (0, 0, 255)
            cv2.putText(frame, f"STATE: {self.decision.state}", (20, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.8, color, 2)
            if self.decision.ear is not None:
                cv2.putText(frame, f"EAR: {self.decision.ear:.3f}", (20, 70), cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)
            scale = min(650 / width, 480 / height)
            resized = cv2.resize(frame, (int(width * scale), int(height * scale)))
            picture = Image.fromarray(cv2.cvtColor(resized, cv2.COLOR_BGR2RGB))
            self.photo = ImageTk.PhotoImage(image=picture)
            self.video.config(image=self.photo, text="")
            self.video.image = self.photo
        except Exception as exc:
            self.last_observation_at = None
            self.decision = self.machine.invalidate("CAMERA ERROR")
            self._show_decision()
            self.description.config(text="Camera processing failed. Stop requested. " + str(exc))
            print("Camera processing error:", exc)
        finally:
            if self.running and not self.closing:
                self.camera_after = self.root.after(20, self.process_frame)

    def close(self):
        self.closing = True
        if self.service_after is not None:
            try:
                self.root.after_cancel(self.service_after)
            except tk.TclError:
                pass
            self.service_after = None
        self.stop_camera()
        self._stop_wire_best_effort()
        if self.serial_conn is not None:
            try:
                self.serial_conn.close()
            except Exception:
                pass
            self.serial_conn = None
        self.mesh.close()
        self.root.destroy()


def main():
    root = tk.Tk()
    root.withdraw()
    try:
        load_runtime()
        VigilApp(root)
    except Exception as exc:
        messagebox.showerror("VIGIL AI could not start", str(exc), parent=root)
        root.destroy()
        return 1
    root.deiconify()
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
