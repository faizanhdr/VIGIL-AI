# VIGIL AI — reconstructed project code

Rebuilt on 20 December 2026 from the supplied VIGIL AI report and Python application. The lost motor-control sketch has been reconstructed. This package includes the matching updated Python application; use the two together.

## Start here on your Windows laptop

1. Extract the entire ZIP to a normal folder, such as your Desktop. Keep all the files together.
2. Open **VIGIL_Controller/VIGIL_Controller.ino** in Arduino IDE.
3. Select **Arduino Nano** (classic ATmega328P) and its COM port, as specified by the report. The same sketch also compiles for **Arduino UNO R3** if that is the board actually assembled. For a Nano clone that fails upload with the normal processor option, try **ATmega328P (Old Bootloader)**.
4. Check the wiring table below, then upload the sketch. No extra Arduino libraries are needed.
5. Close Arduino Serial Monitor and Serial Plotter so the Python application can use the COM port.
6. Install **64-bit Python 3.12** if it is not already installed. Run **install_windows.cmd** once. This creates a project-local .venv and installs the pinned packages. Internet is needed for this installation.
7. Run **run_windows.cmd**. Choose the board's COM port, click **Connect Board**, and wait for **Firmware confirmed**. Then click **Start Camera**.
8. Face the webcam with eyes open. After 0.3 seconds of confirmed open eyes, the normal command can be sent. Begin with the prototype supported so unexpected wheel movement cannot move it off the bench.

If you prefer PowerShell, open it inside the extracted project folder and run:

    py -3.12 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    .\.venv\Scripts\python.exe vigil_ai.py

No virtual-environment activation or execution-policy change is needed. The provided .cmd scripts perform the same setup and launch steps.

## Wiring from the report

These are Arduino digital pin labels, not physical header position numbers.

| Arduino Nano / UNO pin | Connection | Purpose |
| --- | --- | --- |
| D8 | Green LED anode through one series resistor | Normal indicator |
| D7 | Orange LED anode through one series resistor | Warning indicator |
| D9 | Red LED anode through one series resistor | Stopped / alarm indicator |
| D4 | L298N IN3 | Motor direction |
| D5 | L298N IN4 | Motor direction |
| D6 | L298N ENB | Motor PWM |
| GND | Driver GND, LED cathodes, and supply common ground | Shared reference |
| — | Motor between OUT3 and OUT4 | L298N channel B |

Use one current-limiting resistor for each LED (for example, 330 ohms for typical indicator LEDs on this 5 V board). LEDs are active HIGH.

**Remove the L298N ENB jumper before connecting D6 to ENB.** This is the channel-B speed-enable jumper; it is not the module's separate 5 V regulator jumper. Use the motor supply and module logic-power arrangement appropriate for the hardware you already assembled. Do not supply motor current from an Arduino output or its 5 V pin.

A 10-kilohm pull-down from ENB to GND is recommended to keep the driver disabled while the controller resets or loses power. A firmware watchdog works only while the controller remains powered and running.

If the wheel rotates in the unwanted direction, switch off motor power and swap the two motor leads on OUT3/OUT4. This project uses one fixed direction; steering and reverse are outside this implementation.

## Behavior

The eye-aspect-ratio threshold remains **0.21**. Both eyes are used.

| Observation | Decision / command | Intended controller outputs |
| --- | --- | --- |
| Startup or open eyes not yet confirmed | WAITING / VERIFYING, A | Red, PWM 0 |
| Open eyes confirmed for 0.3 s | AWAKE, N | Green, PWM 180 |
| Brief closure below 0.5 s, after a valid awake state | BLINKING, N | Continue normal command |
| Closure from 0.5 s until alarm threshold, while armed | DROWSY, W | Orange, PWM 90 |
| Closure reaches alarm threshold (default 1.5 s) | ALARM, A | Red, PWM 0; laptop alarm |
| No face, unusable eye geometry, camera error, or stale frame | A | Red, PWM 0; re-confirm open eyes before motion |
| Stop Camera or normal app exit | A | Stop request |
| No valid serial command for 1000 ms | Controller watchdog | Red, PWM 0 |
| Controller ACK loss, invalid reply/error, or active watchdog report | Connection fault | Stop request, then reconnect required |

At startup, after an alarm, and after tracking loss, closed eyes cannot start the motor at the warning setting. Open eyes must be confirmed again. Recovery after a normal short blink or a pre-alarm warning does not require a new connection.

The alarm-delay slider is restricted to 0.6–3.5 seconds, so it remains longer than the 0.5-second warning threshold. The interface calls the prolonged-closure state **ALARM**; it does not claim to establish physiological sleep.

The blink counter counts closures from 0.05 seconds to below 0.5 seconds that began while the system was armed. It is still an approximate classroom measurement.

PWM 180 and 90 are approximately 71% and 35% duty-cycle settings, not measured motor RPM. A stop disables ENB and makes IN3/IN4 LOW; the wheel can coast before coming to rest. Measure actual wheel stopping time separately.

## Communication and freshness

The link uses **9600 baud, 8N1**, with one command per newline-terminated line:

| Host message | Reply after application |
| --- | --- |
| N followed by newline | ACK,N,180 |
| W followed by newline | ACK,W,90 |
| A followed by newline | ACK,A,0 |

The firmware announces **READY,VIGIL,1** at startup. It emits **TIMEOUT,A,0** once when the 1000 ms command watchdog expires, and **ERR,COMMAND** for a malformed command. LF and CRLF line endings are accepted. Empty, oversized, and invalid messages do not refresh the watchdog.

Python refreshes commands every 200 ms. Motion is permitted only with a compatible firmware handshake, recent controller acknowledgments, and camera observations no more than 500 ms old. Capture and inference time are included in the freshness check; a long gap resets eye-state timing.

Both camera processing and heartbeat servicing use the GUI event loop. If this loop hangs, it cannot continue sending a stale moving command from a background heartbeat thread; the controller's own timeout is the fallback. The alarm sound alone runs in a background thread.

The app tolerates a stopped watchdog message during initial USB reset/handshake. Once connected, a watchdog event or loss of acknowledgments requires reconnecting. A rebooted board must handshake again and eye-open confirmation restarts.

The GUI distinguishes requested commands from controller acknowledgments. **An ACK confirms applied firmware outputs; it does not measure motor speed or physical stopping.**

### Important compatibility note

The original Python app sent commands only when the state changed. It is not compatible with the new watchdog because it would become silent during a steady state. **Use the reconstructed Python app with the reconstructed sketch.** Typing N once in Serial Monitor also lasts only until the watchdog expires; that is expected.

## Files

| File | Purpose |
| --- | --- |
| vigil_ai.py | Webcam, Face Mesh, Tkinter GUI, serial I/O, alarm |
| vigil_core.py | Testable eye-state and serial-session logic |
| VIGIL_Controller/VIGIL_Controller.ino | Reconstructed firmware |
| requirements.txt | Pinned Python package set |
| install_windows.cmd | Create the Python 3.12 environment and install packages |
| run_windows.cmd | Start the application |
| tests/ | Automated logic and firmware simulation checks |
| VALIDATION.md | What was verified and what still requires hardware |
| REPORT_UPDATES.md | Changes needed to align the report with this implementation |

MediaPipe and OpenCV inference run locally after installation. This code does not upload webcam frames, record videos, or save facial images. The three recent alert entries are held in memory; they are not a persistent test log.

## Troubleshooting

**MediaPipe has no solutions attribute:** use the supplied Python 3.12 environment and pinned MediaPipe 0.10.21. Do not run the file with an unrelated Python installation. Do not name a local file mediapipe.py.

**COM port unavailable:** reconnect the USB cable, click Refresh Ports, close Serial Monitor/Plotter, and check the Windows device/USB-serial driver. Select the actual board's COM port.

**Handshake fails:** upload the supplied sketch, select the correct port, and reconnect. The old serial-only test sketch will not pass the firmware handshake.

**Motor starts then stops after about one second:** make sure the new Python app is running and connected; the watchdog deliberately stops a controller receiving no periodic valid command.

**LEDs change but motor does not turn:** check the motor power, common ground, channel B wiring, D6-to-ENB connection, and removal of the ENB jumper. Some motors cannot turn under their load at PWM 90; adjust WARNING_PWM only after bench observation, then update the host's COMMAND_PWM mapping and report to match.

**STALE FRAME appears:** close other camera/CPU-heavy apps. The app rejects observations whose acquisition plus inference exceeded 500 ms. It also resets timing after a long observation gap.

**Camera unavailable:** close other camera apps. The default camera index is 0; CAMERA_INDEX near the start of vigil_ai.py can be changed if your webcam uses a different index.

**No audible alarm:** check Windows volume/output and test the prolonged-closure state. The Windows build uses winsound; other platforms use Tk's bell and were not the target of the launch scripts.

**The controller is powered only by USB:** unplugging USB also removes its power, so that test does not independently establish firmware timeout behavior. Test loss of host commands while the controller remains powered; verify the ENB pull-down and power wiring separately.

## Final bench demonstration

Show normal operation, ordinary blinking without motor stutter, warning slowdown, prolonged-closure stop and alarm, open-eye recovery, no-face stop, camera stop, and loss of host messages. Record the actual LED and wheel behavior. Use multiple trials and real measured results in the report.

This is a classroom prototype for a small robot. It has not been validated for controlling a road vehicle.

## Sources for reconstruction and setup

- Supplied project report: hardware pin table (section 5.2), state logic (6.3), serial contract (6.4), and firmware description (6.6).
- Supplied Python application for the interface, landmarks, EAR threshold, camera handling, and alarm concept.
- MediaPipe Face Mesh documentation: https://chuoling.github.io/mediapipe/solutions/face_mesh.html
- MediaPipe 0.10.21 Windows CPython 3.12 wheels: https://pypi.org/project/mediapipe/0.10.21/
- OpenCV package guidance (install one distribution): https://pypi.org/project/opencv-contrib-python/4.11.0.86/
- Arduino PWM reference: https://docs.arduino.cc/tutorials/generic/secrets-of-arduino-pwm/

