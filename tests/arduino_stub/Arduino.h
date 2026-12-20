#pragma once

// Host-only test double. This is not an Arduino board support package.
#include <cstdint>
#include <deque>
#include <sstream>
#include <string>

using std::uint8_t;
using std::uint32_t;

constexpr int LOW = 0;
constexpr int HIGH = 1;
constexpr int OUTPUT = 1;
#define F(text) text

inline uint32_t fakeMillis = 0;
inline int pinModes[32] = {};
inline int digitalValues[32] = {};
inline int pwmValues[32] = {};

inline uint32_t millis() { return fakeMillis; }
inline void pinMode(uint8_t pin, int mode) { pinModes[pin] = mode; }
inline void digitalWrite(uint8_t pin, int value) { digitalValues[pin] = value; }
inline void analogWrite(uint8_t pin, int value) { pwmValues[pin] = value; }

class MockSerial {
 public:
  unsigned long baud = 0;
  std::deque<unsigned char> input;
  std::string output;

  void begin(unsigned long value) { baud = value; }
  int available() const { return static_cast<int>(input.size()); }
  int read() {
    if (input.empty()) return -1;
    const int result = input.front();
    input.pop_front();
    return result;
  }
  void feed(const std::string& bytes) {
    for (unsigned char value : bytes) input.push_back(value);
  }
  void print(unsigned char value) { print(static_cast<unsigned int>(value)); }
  void print(signed char value) { print(static_cast<int>(value)); }
  template <typename T> void print(const T& value) {
    std::ostringstream stream;
    stream << value;
    output += stream.str();
  }
  void println() { output += '\n'; }
  template <typename T> void println(const T& value) {
    print(value);
    println();
  }
};

inline MockSerial Serial;
