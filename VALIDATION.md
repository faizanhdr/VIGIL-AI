# VIGIL AI reconstruction — validation record

Date: 20 December 2026.

## Automated behavior tests

Command run from the project folder:

    python -m unittest discover -s tests -v

Result: **43 tests passed**.

| Group | Count | Coverage |
| --- | ---: | --- |
| Pure Python decision and protocol logic | 22 | Open-eye confirmation, blink grace, warning/alarm thresholds, no-face/alarm recovery, invalid values, heartbeat, firmware handshake, ACK loss, wrong ACKs, reset, stale samples |
| Actual Arduino sketch under simulated Arduino I/O | 11 | Stopped startup, exact motor/LED outputs, N/W/A replies, LF/CRLF parsing, malformed/oversized commands, timeout, valid refresh, partial-frame discard, uint32 clock wrap, bounded serial processing |
| Actual application callbacks with mocked camera/serial/UI | 10 | Slow camera capture, slow inference, observation gaps, fresh-frame path, no face/camera failure, camera stop, ACK loss, partial writes, controller reset, controller error |

The firmware simulation compiles the actual .ino with g++ and stubbed Arduino I/O. It does not replace the actual AVR compilation recorded below. On a machine without g++, the firmware simulation tests are explicitly skipped; the 32 Python tests still run.

The review found and corrected three integration issues before the final test run: capture time initially excluded from freshness, a fresh frame concealing a previous observation gap, and ignored controller error replies.

## Actual Arduino target compilation

| Board | FQBN | Flash used | Global RAM used | Result |
| --- | --- | ---: | ---: | --- |
| UNO R3 | arduino:avr:uno | 2,852 / 32,256 bytes (8%) | 197 / 2,048 bytes (9%) | PASS |
| Classic Nano ATmega328P | arduino:avr:nano:cpu=atmega328 | 2,852 / 30,720 bytes (9%) | 197 / 2,048 bytes (9%) | PASS |

Build tools: Arduino CLI 1.6.1; official Arduino AVR Boards 1.8.8; AVR GCC 7.3.0-atmel3.6.1-arduino7. All-warnings mode was enabled. Warnings were limited to unused parameters in Arduino's own new.cpp; none originated in the sketch.

The build tools were installed in a temporary isolated workspace. No board was uploaded or accessed.

## Python dependencies and native runtime

- The full pinned package set was successfully resolved for **64-bit Windows / CPython 3.12** using binary wheels.
- The same versions installed successfully in an isolated **Linux CPython 3.12.16** environment.
- pip check reported **no broken requirements**.
- The real application runtime loader successfully imported its dependencies.
- MediaPipe **0.10.21**, OpenCV **4.11.0**, NumPy **1.26.4**, and pyserial **3.5** were loaded successfully.
- A real MediaPipe FaceMesh instance initialized with refined landmarks and processed a blank 640-by-480 RGB test frame on the CPU. It correctly returned no face for that blank image.
- pyserial wrote and read the A-newline message through its virtual loopback interface.

A blank-frame inference is a native-library/API smoke test. It is not a validation of eye detection, drowsiness classification accuracy, frame rate, or live-camera performance.

## Not established by these checks

The following still require the assembled prototype and its Windows laptop:

- Actual electrical connections, power supplies, and motor-driver enable wiring.
- Live webcam/lighting/glasses/head-pose behavior.
- Windows camera backend operation and desktop window appearance.
- Audible alarm playback on the selected Windows audio output.
- Physical serial delivery to the actual board.
- Correct LED colors, wheel direction, normal/reduced rotation, and physical stopping.
- Actual end-to-end latency, accuracy, false-alert rate, or motor speed.

The controller watchdog disables drive after 1000 ms without a valid control message while the MCU is powered and executing. This is not a claim that the physical wheel reaches zero RPM exactly 1000 ms after a cable is removed.

## Re-run tests

From the project folder:

    python -m unittest discover -s tests -v

Only the Python standard library is required for the decision/protocol and mocked callback tests. The 11 firmware simulations additionally require a working g++ command.

Actual board compilation can be reproduced with Arduino CLI plus the Arduino AVR Boards core:

    arduino-cli compile --fqbn arduino:avr:uno VIGIL_Controller
    arduino-cli compile --fqbn arduino:avr:nano:cpu=atmega328 VIGIL_Controller

No physical accuracy or response-time numbers are supplied. Record those after the team's own bench demonstration.

