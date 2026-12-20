/*
  VIGIL AI classroom controller -- Arduino Nano (classic) / UNO R3
  Target MCU: ATmega328P. No external Arduino libraries are required.

  Wiring (matches the supplied project report):
    D8 -> green LED through a series resistor (active HIGH)
    D7 -> orange LED through a series resistor (active HIGH)
    D9 -> red LED through a series resistor (active HIGH)
    D4 -> L298N IN3
    D5 -> L298N IN4
    D6 -> L298N ENB (PWM); REMOVE the ENB jumper
    Motor -> L298N OUT3 and OUT4 (channel B)
    Nano GND, motor-driver GND, and motor-supply GND must be common.
    Power the motor from its appropriate supply, not a Nano GPIO/5 V pin.

  USB serial: 9600 baud, one whole command per LF or CRLF-terminated line:
    N -> green LED, forward direction, PWM 180
    W -> orange LED, forward direction, PWM 90
    A -> red LED, ENB disabled, both direction inputs LOW

  Responses:
    READY,VIGIL,1     sent once when setup completes
    ACK,N,180        valid N command applied
    ACK,W,90         valid W command applied
    ACK,A,0          valid A command applied
    TIMEOUT,A,0      stopped after 1000 ms without a valid command; once
    ERR,COMMAND      malformed/oversized line; stopped immediately

  The laptop must resend a valid control command every 200 ms only while
  observations are fresh. Invalid/incomplete lines do not refresh the
  watchdog. The firmware starts stopped and has no standalone run mode.

  PWM numbers are duty-cycle settings, not measured motor speeds. This
  sketch has no motor-speed sensor and does not claim hardware validation.
*/

#include <Arduino.h>

const uint8_t GREEN_LED_PIN = 8;
const uint8_t ORANGE_LED_PIN = 7;
const uint8_t RED_LED_PIN = 9;

const uint8_t MOTOR_IN3_PIN = 4;
const uint8_t MOTOR_IN4_PIN = 5;
const uint8_t MOTOR_ENB_PIN = 6;

const uint8_t NORMAL_PWM = 180;
const uint8_t WARNING_PWM = 90;
const unsigned long SERIAL_BAUD = 9600UL;
const uint32_t COMMAND_TIMEOUT_MS = 1000UL;
const uint8_t MAX_RX_BYTES_PER_LOOP = 32;

// A valid frame body is one command byte plus an optional trailing CR.
// No String objects, dynamic buffers, or blocking read-until calls are used.
char receiveBuffer[2];
uint8_t receiveLength = 0;
bool discardUntilNewline = false;

uint32_t lastValidCommandMs = 0;
bool timeoutReported = false;

bool isControlCommand(char command) {
  return command == 'N' || command == 'W' || command == 'A';
}

uint8_t commandPwm(char command) {
  if (command == 'N') {
    return NORMAL_PWM;
  }
  if (command == 'W') {
    return WARNING_PWM;
  }
  return 0;
}

void applyCommand(char command) {
  const uint8_t pwm = commandPwm(command);

  if (pwm == 0) {
    // Disable the bridge before changing its direction inputs.
    analogWrite(MOTOR_ENB_PIN, 0);
    digitalWrite(MOTOR_IN3_PIN, LOW);
    digitalWrite(MOTOR_IN4_PIN, LOW);
  } else {
    // Direction is fixed; this prototype never commands reverse.
    digitalWrite(MOTOR_IN3_PIN, HIGH);
    digitalWrite(MOTOR_IN4_PIN, LOW);
    analogWrite(MOTOR_ENB_PIN, pwm);
  }

  digitalWrite(GREEN_LED_PIN, command == 'N' ? HIGH : LOW);
  digitalWrite(ORANGE_LED_PIN, command == 'W' ? HIGH : LOW);
  digitalWrite(RED_LED_PIN, pwm == 0 ? HIGH : LOW);
}

void acknowledgeCommand(char command) {
  Serial.print(F("ACK,"));
  Serial.print(command);
  Serial.print(',');
  Serial.println(static_cast<unsigned int>(commandPwm(command)));
}

void rejectFrame() {
  applyCommand('A');
  Serial.println(F("ERR,COMMAND"));
  receiveLength = 0;
  discardUntilNewline = true;
  // An error cannot keep the communication watchdog alive.
}

void checkCommandTimeout(uint32_t now) {
  // Unsigned subtraction remains correct when millis() wraps around.
  if (!timeoutReported &&
      static_cast<uint32_t>(now - lastValidCommandMs) >=
          COMMAND_TIMEOUT_MS) {
    applyCommand('A');
    timeoutReported = true;

    // Do not allow a command fragment from before the timeout to run later.
    if (receiveLength > 0) {
      receiveLength = 0;
      discardUntilNewline = true;
    }

    Serial.println(F("TIMEOUT,A,0"));
  }
}

void receiveByte(char incoming) {
  if (incoming == '\n') {
    if (discardUntilNewline) {
      discardUntilNewline = false;
      receiveLength = 0;
      return;
    }

    const bool validBody =
        (receiveLength == 1 ||
         (receiveLength == 2 && receiveBuffer[1] == '\r')) &&
        isControlCommand(receiveBuffer[0]);

    if (validBody) {
      const char command = receiveBuffer[0];
      lastValidCommandMs = millis();
      timeoutReported = false;
      applyCommand(command);
      acknowledgeCommand(command);
    } else {
      // This newline already completes the invalid frame.
      applyCommand('A');
      Serial.println(F("ERR,COMMAND"));
    }

    receiveLength = 0;
    return;
  }

  if (discardUntilNewline) {
    return;
  }

  if (receiveLength >= sizeof(receiveBuffer)) {
    rejectFrame();
    return;
  }

  receiveBuffer[receiveLength++] = incoming;

  // Reject as soon as a frame cannot possibly be a valid whole command.
  if ((receiveLength == 1 && !isControlCommand(incoming)) ||
      (receiveLength == 2 && incoming != '\r')) {
    rejectFrame();
  }
}

void setup() {
  // Write inactive output levels before making the motor pins outputs.
  digitalWrite(MOTOR_ENB_PIN, LOW);
  digitalWrite(MOTOR_IN3_PIN, LOW);
  digitalWrite(MOTOR_IN4_PIN, LOW);

  pinMode(MOTOR_ENB_PIN, OUTPUT);
  pinMode(MOTOR_IN3_PIN, OUTPUT);
  pinMode(MOTOR_IN4_PIN, OUTPUT);
  pinMode(GREEN_LED_PIN, OUTPUT);
  pinMode(ORANGE_LED_PIN, OUTPUT);
  pinMode(RED_LED_PIN, OUTPUT);

  applyCommand('A');
  Serial.begin(SERIAL_BAUD);
  lastValidCommandMs = millis();
  Serial.println(F("READY,VIGIL,1"));
}

void loop() {
  checkCommandTimeout(millis());

  // Bound each pass and check the watchdog while draining a serial backlog.
  for (uint8_t processed = 0;
       processed < MAX_RX_BYTES_PER_LOOP && Serial.available() > 0;
       ++processed) {
    checkCommandTimeout(millis());
    const int incoming = Serial.read();
    if (incoming >= 0) {
      receiveByte(static_cast<char>(incoming));
    }
  }

  checkCommandTimeout(millis());
}
