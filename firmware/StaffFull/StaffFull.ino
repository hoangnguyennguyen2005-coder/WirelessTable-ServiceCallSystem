#include <SSD1306Ascii.h>
#include <SSD1306AsciiWire.h>
#define OLED_ADDR 0x3C
#include <Arduino.h>
#include <EEPROM.h>
#include <SPI.h>
#include <RF24.h>
#include <Wire.h>
#include <avr/pgmspace.h>

class Handheld {
  static constexpr uint16_t Venue = 1, Device = 101;
  static constexpr uint8_t AcceptPin = 2, MotorPin = 6, FrameSize = 31;
  static constexpr uint8_t MotorOn = HIGH; // Use LOW for an active-low driver.
  static constexpr uint8_t MotorOff = MotorOn == HIGH ? LOW : HIGH;
  static constexpr uint16_t ContactMs = 2000, WindowMs = 250;
  static constexpr uint16_t AppliedRetryMs = 1000;
  static constexpr uint8_t AppliedSlots = 4, AppliedMaxAttempts = 3;

  enum Kind : uint8_t {
    Poll = 8, Applied = 9, Accept = 10, Dispatch = 24,
    Receipt = 25, Cancel = 26, Status = 27, TaskName = 28, Error = 255
  };
  enum State : uint8_t { Idle, Offered, Waiting, Accepted };
  struct Frame {
    Kind kind;
    uint16_t sequence;
    uint32_t request, revision, tag;
    uint8_t state, category;
    uint16_t data;
  };

  RF24 radio{9, 10, 1000000};
  uint32_t motorStart=0;
  uint8_t oledTable = 0, oledCategory = 0;
  char oledName[14] = ""; // Table name set on the PC; empty until TASK_NAME arrives.
  bool oledReady = false, oledDirty = true;
  uint32_t boot = 0, nextContact = 0, windowStart = 0, nextReport = 0;
  uint32_t request = 0, revision = 0, changed = 0;
  uint32_t pressedRequest = 0, pressedRevision = 0;
  uint16_t eventSequence = 0, contactSequence = 0, acceptSequence = 0;
  bool ready = false, windowOpen = false, received = false, radioAck = false;
  bool rawButton = HIGH, stableButton = HIGH;
  State state = Idle;
  Frame reports[AppliedSlots];
  uint8_t reportHead = 0, reportCount = 0, reportAttempts = 0;

  void showTask(uint8_t table, uint8_t category) {
    if (oledTable == table && oledCategory == category) return;
    oledTable = table;
    oledCategory = category;
    oledDirty = true;
  }

  SSD1306AsciiWire oled;
  bool present(){
    Wire.beginTransmission(OLED_ADDR);
    return Wire.endTransmission()==0 && !Wire.getWireTimeoutFlag();
  }
  void refreshOled() {
    if (!oledDirty) return;
    oledDirty=false;
    char title[14]="BAN 00";
    title[4]+=oledTable/10; title[5]+=oledTable%10;
    if (oledName[0]) strcpy(title,oledName);
    char line[11]="";
    if (state!=Idle) strcpy(line,oledCategory==1 ? "SERVICE" : "BILL");
    if (state==Waiting) strcat(line,"...");
    if (state==Accepted) strcat(line," OK");
    Serial.print(state==Idle ? "IDLE" : title); Serial.print(' '); Serial.println(line);
    if (!oledReady) return;
    oled.clear();
    // 128 px holds 10 double-size characters; a longer name uses the normal size.
    if (state!=Idle && strlen(title)>10) oled.set1X(); else oled.set2X();
    oled.setCursor(0,0); oled.print(state==Idle?"CHO VIEC":title);
    oled.set2X();
    oled.setCursor(0,2); oled.print(line);
    if(!present()){
      oledReady=false; digitalWrite(MotorPin,MotorOff);
      Serial.println(F("OLED_FAIL RESET"));
    }
  }
  void beginOled(){
    Wire.begin(); Wire.setWireTimeout(25000UL,true); delay(80);
    if (present()) {
      oled.begin(&Adafruit128x32,OLED_ADDR);
      oled.setFont(System5x7); oled.set2X();
      oledReady=true; refreshOled();
    }
    Serial.println(oledReady ? F("OLED OK"):F("OLED FAIL"));
  }
  static uint32_t readLE(const uint8_t *bytes, uint8_t size) {
    uint32_t result = 0;
    for (uint8_t i = 0; i < size; ++i) result |= uint32_t(bytes[i]) << (8 * i);
    return result;
  }

  static void writeLE(uint8_t *bytes, uint32_t value, uint8_t size) {
    for (uint8_t i = 0; i < size; ++i) bytes[i] = value >> (8 * i);
  }

  static uint16_t crc16(const uint8_t *bytes) {
    uint16_t crc = 0xFFFF;
    for (uint8_t i = 0; i < 29; ++i) {
      crc ^= uint16_t(bytes[i]) << 8;
      for (uint8_t bit = 0; bit < 8; ++bit) {
        crc = (crc & 0x8000) ? (crc << 1) ^ 0x1021 : crc << 1;
      }
    }
    return crc;
  }

  bool transmit(const Frame &frame) {
    uint8_t bytes[FrameSize] = {};
    bytes[0] = 2;
    bytes[1] = frame.kind;
    writeLE(bytes + 2, Venue, 2);
    writeLE(bytes + 4, Device, 2);
    writeLE(bytes + 6, boot, 4);
    writeLE(bytes + 10, frame.request, 4);
    writeLE(bytes + 14, frame.sequence, 2);
    writeLE(bytes + 16, frame.revision, 4);
    bytes[20] = frame.state;
    bytes[21] = frame.category;
    writeLE(bytes + 23, frame.data, 2);
    writeLE(bytes + 25, frame.tag, 4);
    writeLE(bytes + 29, crc16(bytes), 2);
    return radio.write(bytes, FrameSize);
  }

  bool decode(const uint8_t *bytes, uint8_t length, Frame &frame) {
    if (length != FrameSize || bytes[0] != 2 || readLE(bytes + 2, 2) != Venue ||
        readLE(bytes + 4, 2) != Device || readLE(bytes + 6, 4) != boot ||
        readLE(bytes + 14, 2) != contactSequence || readLE(bytes + 29, 2) != crc16(bytes)) {
      Serial.println(F("RF_FRAME_REJECTED"));
      return false;
    }
    frame = {Kind(bytes[1]), contactSequence, readLE(bytes + 10, 4), readLE(bytes + 16, 4),
             readLE(bytes + 25, 4), bytes[20], bytes[21], uint16_t(readLE(bytes + 23, 2))};
    return true;
  }

  void report(const Frame &frame) {
    for (uint8_t i = 0; i < reportCount; ++i) {
      const Frame &queued = reports[(reportHead + i) % AppliedSlots];
      if (queued.request == frame.request && queued.revision == frame.revision &&
          queued.tag == frame.tag && queued.state == frame.state) return;
    }
    if (reportCount == AppliedSlots) {
      Serial.println(F("STAFF_APPLIED_QUEUE_FULL"));
      return;
    }
    if (!reportCount) nextReport = millis();
    reports[(reportHead + reportCount) % AppliedSlots] = {
      Applied, ++eventSequence, frame.request, frame.revision,
      frame.tag, frame.state, frame.category, 0
    };
    ++reportCount;
  }

  void sendReport(uint32_t now) {
    if (!reportCount || int32_t(now - nextReport) < 0) return;
    if (transmit(reports[reportHead])) {
      Serial.println(F("STAFF_APPLIED_RF_ACK"));
    } else if (++reportAttempts < AppliedMaxAttempts) {
      nextReport = millis() + AppliedRetryMs;
      Serial.println(F("STAFF_APPLIED_NO_RF_ACK"));
      return;
    } else {
      Serial.println(F("STAFF_APPLIED_RETRY_EXHAUSTED"));
    }
    reportHead = (reportHead + 1) % AppliedSlots;
    --reportCount;
    reportAttempts = 0;
    nextReport = millis();
  }

  // bytes 16..28 hold the name. It only changes text on the display, never the task state.
  void applyName(uint32_t forRequest, const uint8_t *text) {
    if (state == Idle || forRequest != request) return;
    char name[14] = "";
    for (uint8_t i = 0; i < 13 && text[i]; ++i) {
      name[i] = text[i] >= ' ' && text[i] <= '~' ? text[i] : '?';
      name[i + 1] = 0;
    }
    if (!name[0] || !strcmp(name, oledName)) return;
    strcpy(oledName, name);
    oledDirty = true;
  }

  void apply(const Frame &frame) {
    if (!oledReady) return;
    if (frame.kind == Status) {
      Serial.println(F("STAFF_STATUS_RX"));
      return;
    }
    if (frame.kind == Error) {
      Serial.print(F("GW_ERROR_CODE="));
      Serial.println(frame.data);
      return;
    }
    if (!frame.request || !frame.revision || frame.data < 1 || frame.data > 24 ||
        (frame.category != 1 && frame.category != 2)) return;
    const bool same = frame.request == request && frame.revision == revision;
    if (frame.kind == Cancel && frame.state == 3) {
      if (same && state != Idle) {
        state = Idle;
        digitalWrite(MotorPin, MotorOff);
        showTask(0, 0);
        Serial.println(F("DISPATCH_CANCEL_RX MOTOR_OFF"));
      } else if (state == Idle && frame.request == request && frame.revision > revision) {
        revision = frame.revision;
      }
      // This one-task display does not hold a different or retired assignment.
      report(frame);
      return;
    }
    const bool next = (frame.request == request && frame.revision > revision) ||
                      (state == Idle && frame.request != request);
    if (same && state != Idle && frame.kind != Cancel &&
        (frame.data != oledTable || frame.category != oledCategory)) return;
    if (frame.kind == Dispatch && frame.state == 1) {
      if (same && state == Offered) {
        report(frame);
      } else if (next) {
        if (frame.request != request) oledName[0] = 0;
        request = frame.request;
        revision = frame.revision;
        state = Offered;
        motorStart=millis();
        digitalWrite(MotorPin, MotorOn);
        showTask(frame.data, frame.category);
        Serial.print(F("DISPATCH_RX TABLE="));
        Serial.print(frame.data);
        Serial.println(frame.category == 1 ? F(" SERVICE MOTOR_ON") : F(" BILL MOTOR_ON"));
        report(frame);
      }
    } else if (frame.kind == Receipt && frame.state == 2 &&
               ((same && state != Idle) || next)) {
      if (frame.request != request) oledName[0] = 0;
      request = frame.request;
      revision = frame.revision;
      if (state!=Accepted) oledDirty=true;
      state = Accepted;
      digitalWrite(MotorPin, MotorOff);
      showTask(frame.data, frame.category);
      Serial.println(F("ACCEPT_RECEIPT_RX"));
      report(frame);
    }
  }

  void readAccept(uint32_t now) {
    const bool level = digitalRead(AcceptPin);
    if (level != rawButton) {
      rawButton = level;
      changed = now;
      if (level == LOW) {
        pressedRequest = request;
        pressedRevision = revision;
      }
    }
    if (level == stableButton || now - changed < 30) return;
    stableButton = level;
    if (level != LOW || state != Offered ||
        pressedRequest != request || pressedRevision != revision) return;
    state = Waiting; oledDirty=true;
    digitalWrite(MotorPin, MotorOff);
    acceptSequence = ++eventSequence;
    nextContact = now;
    Serial.println(F("ACCEPT_PRESSED MOTOR_OFF WAIT_CONFIRM"));
  }

  void listen() {
    for (uint8_t i = 0; i < 3 && radio.available(); ++i) {
      uint8_t length = radio.getDynamicPayloadSize();
      if (!length || length > 32) {
        radio.flush_rx();
        return;
      }
      uint8_t bytes[32];
      radio.read(bytes, length);
      Frame frame;
      if (decode(bytes, length, frame)) {
        received = true;
        if (frame.kind == TaskName) applyName(frame.request, bytes + 16);
        else apply(frame);
      }
    }
  }

 public:
  void begin() {
    Serial.begin(9600);
    digitalWrite(MotorPin, MotorOff);
    pinMode(MotorPin, OUTPUT);
    pinMode(AcceptPin, INPUT_PULLUP);
    rawButton = stableButton = digitalRead(AcceptPin);
    beginOled();
    ready = radio.begin();
    if (!ready) {
      Serial.println(F("RF_SPI_FAIL"));
      return;
    }
    Serial.println(F("RF_SPI_OK"));
    EEPROM.get(0, boot);
    if (++boot == 0) boot = 1;
    EEPROM.put(0, boot);

    const uint8_t tx[] = {0x50, 0x34, uint8_t(Venue), 0xC3, 0xA5};
    const uint8_t rx[] = {0x50, 0x34, uint8_t(Venue), 0x02, uint8_t(Device - 100)};
    radio.setAddressWidth(5);
    radio.setChannel(76);
    ready = radio.setDataRate(RF24_1MBPS) && radio.isChipConnected();
    if (!ready) {
      Serial.println(F("RF_CONFIG_FAIL"));
      return;
    }
    radio.setCRCLength(RF24_CRC_16);
    radio.setAutoAck(true);
    radio.setRetries(3, 5);
    radio.setPALevel(RF24_PA_LOW);
    radio.enableDynamicPayloads();
    radio.openWritingPipe(tx);
    radio.openReadingPipe(1, rx);
    radio.stopListening();
    nextContact = millis();
    Serial.println(F("PBL4 STAFF B4 READY"));
  }

  void run() {
    if (!oledReady) return;
    if (millis()-motorStart>=700) digitalWrite(MotorPin,MotorOff);
    if (!ready) return;
    const uint32_t now = millis();
    readAccept(now);
    if (windowOpen) {
      if (now - windowStart < WindowMs) {listen(); return;}
      radio.stopListening();
      windowOpen = false;
      // Update I2C outside the RF receive window, before sending STAFF_APPLIED.
      refreshOled();
      if (!received && radioAck) Serial.println(F("RF_RESPONSE_TIMEOUT"));
      return;
    }

    refreshOled();
    if (!oledReady) return;
    if (int32_t(now - nextContact) < 0) {
      sendReport(now);
      return;
    }
    const Frame event = state == Waiting
      ? Frame{Accept, acceptSequence, request, revision, 0, 0, 0, 0}
      : Frame{Poll, ++eventSequence, 0, 0, 0, 0, 0, 0};
    contactSequence = event.sequence;
    radioAck = transmit(event);
    radio.startListening();
    windowStart = millis();
    nextContact = windowStart + ContactMs;
    received = false;
    windowOpen = true;
    Serial.println(radioAck ? F("UPLINK_RF_ACK") : F("UPLINK_NO_RF_ACK"));
  }
};

Handheld handheld;

void setup() { handheld.begin(); }
void loop() { handheld.run(); }
