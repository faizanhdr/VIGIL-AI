// Compile the actual controller sketch against mock Arduino I/O.
// These tests validate logic only: no AVR compilation, electrical checks,
// motor mechanics, serial-driver timing, or real board validation occurs.
#include "arduino_stub/Arduino.h"
#include <iostream>
#include <stdexcept>
#include <string>
#include "../VIGIL_Controller/VIGIL_Controller.ino"

void require(bool condition, const std::string& message) {
  if (!condition) throw std::runtime_error(message);
}

void send(const std::string& bytes) {
  Serial.feed(bytes);
  int passes = 0;
  do {
    loop();
    require(++passes < 1024, "serial input did not drain");
  } while (Serial.available());
}

void expectState(char command) {
  const int expectedPwm = command == 'N' ? 180 : command == 'W' ? 90 : 0;
  require(pwmValues[6] == expectedPwm, "wrong motor PWM");
  require(digitalValues[8] == (command == 'N'), "wrong green LED");
  require(digitalValues[7] == (command == 'W'), "wrong orange LED");
  require(digitalValues[9] == (command == 'A'), "wrong red LED");
  require(digitalValues[4] == (command != 'A'), "wrong motor IN3");
  require(digitalValues[5] == LOW, "wrong motor IN4");
}

void testBoot() {
  expectState('A');
  require(Serial.baud == 9600UL, "wrong serial baud");
  require(Serial.output == "READY,VIGIL,1\n", "missing exact ready banner");
  for (int pin : {4, 5, 6, 7, 8, 9}) {
    require(pinModes[pin] == OUTPUT, "required pin is not an output");
  }
}

void testCommands() {
  Serial.output.clear();
  send("N\n");
  expectState('N');
  send("W\r\n");
  expectState('W');
  send("A\n");
  expectState('A');
  require(Serial.output == "ACK,N,180\nACK,W,90\nACK,A,0\n",
          "command acknowledgements differ");
}

void testCompleteFrames() {
  Serial.output.clear();
  send("N");
  expectState('A');
  require(Serial.output.empty(), "incomplete command was acknowledged");
  fakeMillis = 100;
  send("\n");
  expectState('N');
  send("W\r");
  expectState('N');
  send("\n");
  expectState('W');
}

void testMalformedFrames() {
  const std::string cases[] = {"X\n", "NN\n", "N W\n", "n\n", "\n",
                             "\r\n", "N\rX\n", "N\r\r\n",
                             std::string("N\0\n", 3),
                             std::string(100, 'X') + "\n"};
  for (const auto& invalid : cases) {
    send("N\n");
    expectState('N');
    Serial.output.clear();
    send(invalid);
    expectState('A');
    require(Serial.output == "ERR,COMMAND\n", "bad frame error count/content");
    send("W\n");
    expectState('W');
  }
}

void testRejectImmediately() {
  send("N\n");
  Serial.output.clear();
  send("X");
  expectState('A');
  require(Serial.output == "ERR,COMMAND\n", "bad byte did not stop immediately");
  send("N\n");  // Still part of the rejected line: must be discarded.
  expectState('A');
  require(Serial.output == "ERR,COMMAND\n", "discarded tail was executed");
  send("N\n");
  expectState('N');
}

void testTimeout() {
  send("N\n");
  Serial.output.clear();
  fakeMillis = 999;
  loop();
  expectState('N');
  fakeMillis = 1000;
  loop();
  expectState('A');
  require(Serial.output == "TIMEOUT,A,0\n", "timeout deadline/report differs");
  fakeMillis = 5000;
  loop();
  require(Serial.output == "TIMEOUT,A,0\n", "timeout repeatedly reported");
  send("W\n");
  expectState('W');
  fakeMillis = 6000;
  loop();
  expectState('A');
}

void testHeartbeat() {
  send("N\n");
  for (uint32_t at = 200; at <= 3000; at += 200) {
    fakeMillis = at;
    send("N\n");
    expectState('N');
  }
  require(Serial.output.find("TIMEOUT") == std::string::npos,
          "valid heartbeats timed out");
  fakeMillis = 3999;
  loop();
  expectState('N');
  fakeMillis = 4000;
  loop();
  expectState('A');
}

void testInvalidDoesNotRefresh() {
  send("N\n");
  fakeMillis = 900;
  send("X\n");
  Serial.output.clear();
  fakeMillis = 1000;
  loop();
  expectState('A');
  require(Serial.output == "TIMEOUT,A,0\n", "invalid data refreshed watchdog");
}

void testPartialTimeout() {
  send("N\n");
  fakeMillis = 900;
  send("N");
  fakeMillis = 1000;
  loop();
  expectState('A');
  Serial.output.clear();
  fakeMillis = 1001;
  send("\n");
  expectState('A');
  require(Serial.output.empty(), "pre-timeout fragment ran after timeout");
  send("N\n");
  expectState('N');
}

void testClockRollover() {
  fakeMillis = UINT32_MAX - 500U;
  send("N\n");
  Serial.output.clear();
  fakeMillis = 498U;  // 999 ms after the last valid command.
  loop();
  expectState('N');
  fakeMillis = 499U;  // 1000 ms after the last valid command.
  loop();
  expectState('A');
  require(Serial.output == "TIMEOUT,A,0\n", "32-bit rollover timeout failed");
}

void testBoundedBacklog() {
  send("N\n");
  Serial.feed(std::string(100, 'X') + "\n");
  loop();
  expectState('A');
  require(Serial.available() >= 69, "loop consumed an unbounded byte backlog");
  fakeMillis = 1000;
  loop();
  require(Serial.output.find("TIMEOUT,A,0\n") != std::string::npos,
          "serial backlog prevented watchdog evaluation");
}

int main(int argc, char** argv) {
  try {
    require(argc == 2, "pass exactly one test name");
    setup();
    const std::string name = argv[1];
    if (name == "boot") testBoot();
    else if (name == "commands") testCommands();
    else if (name == "complete_frames") testCompleteFrames();
    else if (name == "malformed_frames") testMalformedFrames();
    else if (name == "reject_immediately") testRejectImmediately();
    else if (name == "timeout") testTimeout();
    else if (name == "heartbeat") testHeartbeat();
    else if (name == "invalid_no_refresh") testInvalidDoesNotRefresh();
    else if (name == "partial_timeout") testPartialTimeout();
    else if (name == "clock_rollover") testClockRollover();
    else if (name == "bounded_backlog") testBoundedBacklog();
    else throw std::runtime_error("unknown test name");
    std::cout << "PASS " << name << '\n';
    return 0;
  } catch (const std::exception& error) {
    std::cerr << "FAIL: " << error.what() << '\n';
    return 1;
  }
}
