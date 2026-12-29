/* PBL4 UT05 Gateway B4, ESP32-C3 only.
 * Based on GatewayFull.ino in PBL4_03_Gateway(1).pdf.
 * USB CDC 115200, New Line. PING -> READY; RUN -> 9 controlled cases.
 * No radio transmission in this fixture; restore GatewayFull for real RF tests.
 */
/* PBL4 Gateway B R01 — ESP32-C3 + nRF24L01+ (UT-06 wiring).
 * RF: Protocol v2, 31 bytes LE, CRC16-CCITT-FALSE over bytes 0..28.
 * USB: NDJSON v2, 115200 8N1, LF, up to 4096 bytes before LF.
 * Build: ESP32C3 Dev Module, USB CDC On Boot Enabled, RF24 1.6.2.
 * cJSON is supplied by the ESP32 3.3.12 SDK.
 *
 * Share these RF address arrays with the other firmware owners, in order:
 *   common uplink  {0x50,0x34,0x01,0xC3,0xA5}
 *   table N        {0x50,0x34,0x01,0x01,N}, N=1..24
 *   staff 100+N    {0x50,0x34,0x01,0x02,N}, N=1..2
 * RF data field at offset 23: mV on telemetry uplink, table_id on
 * DISPATCH/ACCEPT_RECEIPT/DISPATCH_CANCEL, open_tasks on STAFF_STATUS,
 * reason code on ERROR. Offset 14 on a reply echoes its contact sequence.
 * PC is the sole source of application receipts and workflow state.
 */
#include <Arduino.h>
#include <SPI.h>
#include <RF24.h>
#include <cJSON.h>
#include <esp_random.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

class Gateway {
  static constexpr uint16_t Venue = 1;
  static constexpr size_t FrameSize = 31;
  static constexpr size_t UsbLimit = 4096;
  static constexpr size_t NodeCount = 26;
  static constexpr uint32_t WindowMs = 250;
  static constexpr uint32_t SettleMs = 3;
  static constexpr uint32_t TxGuardMs = 15;
  static constexpr uint32_t PartialMs = 2000;
  static constexpr uint32_t UsbDropMs = 30;
  static constexpr size_t QueueSize = 16;
  static constexpr size_t TagCount = 48;

  enum Kind : uint8_t {
    Call = 1, Poll = 2, Done = 3, Applied = 4, DeviceStatus = 5, Hello = 6,
    StaffPoll = 8, StaffApplied = 9, StaffAccept = 10,
    CallReceipt = 16, SetStatus = 17, DoneReceipt = 18,
    Dispatch = 24, AcceptReceipt = 25, Cancel = 26, StaffStatus = 27, Error = 255,
  };

  struct Frame {
    Kind kind{};
    uint16_t node{}, sequence{}, data{};
    uint32_t boot{}, reference{}, revision{}, tag{};
    uint8_t state{}, category{}, flags{};
  };
  struct Contact {
    Frame uplink{};
    uint32_t opened{};
    uint32_t generation{};
    bool active{};
  };
  struct TableLink {
    uint32_t boot{}, token{};
    char request[37]{};
  };
  struct TagLink {
    Frame command{};
    char uuid[37]{};
  };
  struct RadioReply {
    Frame frame{};
    uint32_t generation{};
  };
  struct UsbReply {
    char bytes[512]{};
    size_t size{}, sent{};
    uint32_t queued{};
    bool expires{};
  };

  RF24 radio{3, 10, 1000000};  // CE, CSN, SPI clock
  bool radioReady{}, usbPresent{};
  uint32_t lastUsbConnected{};
  Contact contacts[NodeCount]{};
  TableLink tableLinks[24]{};
  TagLink tags[TagCount]{};
  size_t nextTagSlot{};
  uint32_t gatewayBoot{}, nextTag{}, nextGeneration{};

  RadioReply down[QueueSize]{};
  size_t downHead{}, downCount{};
  UsbReply up[QueueSize]{};
  size_t upHead{}, upCount{};
  char input[UsbLimit + 1]{};
  size_t used{};
  uint32_t lastByte{};
  bool discard{};
  uint32_t rfIn{}, rfRejected{}, usbRejected{}, expired{}, txOK{}, txFail{}, drops{};

  bool utActive{};
  uint32_t utClock{}, utSent{};
  uint8_t utPipe[5]{}, utBytes[FrameSize]{};
  uint32_t nowMs() const { return utActive ? utClock : millis(); }

  static bool equal(const char *a, const char *b) { return a && b && strcmp(a, b) == 0; }
  static bool table(uint16_t id) { return id >= 1 && id <= 24; }
  static bool staff(uint16_t id) { return id >= 101 && id <= 102; }
  static size_t slot(uint16_t id) { return table(id) ? id - 1 : 24 + id - 101; }
  static const char *name(Kind kind) {
    switch (kind) {
      case Call: return "CALL";
      case Poll: return "STATUS_POLL";
      case Done: return "DONE";
      case Applied: return "STATUS_APPLIED";
      case DeviceStatus: return "DEVICE_STATUS";
      case Hello: return "NODE_HELLO";
      case StaffPoll: return "STAFF_POLL";
      case StaffApplied: return "STAFF_APPLIED";
      case StaffAccept: return "STAFF_ACCEPT";
      case CallReceipt: return "CALL_RECEIPT";
      case SetStatus: return "SET_REQUEST_STATUS";
      case DoneReceipt: return "DONE_RECEIPT";
      case Dispatch: return "DISPATCH";
      case AcceptReceipt: return "ACCEPT_RECEIPT";
      case Cancel: return "DISPATCH_CANCEL";
      case StaffStatus: return "STAFF_STATUS";
      case Error: return "ERROR";
      default: return "";
    }
  }
  static bool opensWindow(Kind kind) {
    return kind == Call || kind == Poll || kind == Done || kind == Hello ||
           kind == StaffPoll || kind == StaffAccept;
  }
  static uint16_t get16(const uint8_t *p) { return uint16_t(p[0]) | (uint16_t(p[1]) << 8); }
  static uint32_t get32(const uint8_t *p) {
    return uint32_t(get16(p)) | (uint32_t(get16(p + 2)) << 16);
  }
  static void put16(uint8_t *p, uint16_t value) { p[0] = value; p[1] = value >> 8; }
  static void put32(uint8_t *p, uint32_t value) {
    put16(p, value); put16(p + 2, value >> 16);
  }
  static uint16_t crc16(const uint8_t *bytes, size_t count) {
    uint16_t crc = 0xFFFF;
    for (size_t i = 0; i < count; ++i) {
      crc ^= uint16_t(bytes[i]) << 8;
      for (int bit = 0; bit < 8; ++bit) {
        crc = uint16_t((crc << 1) ^ ((crc & 0x8000) ? 0x1021 : 0));
      }
    }
    return crc;
  }
  static void encode(const Frame &f, uint8_t *bytes) {
    bytes[0] = 2; bytes[1] = f.kind;
    put16(bytes + 2, Venue); put16(bytes + 4, f.node);
    put32(bytes + 6, f.boot); put32(bytes + 10, f.reference);
    put16(bytes + 14, f.sequence); put32(bytes + 16, f.revision);
    bytes[20] = f.state; bytes[21] = f.category; bytes[22] = f.flags;
    put16(bytes + 23, f.data); put32(bytes + 25, f.tag);
    put16(bytes + 29, crc16(bytes, 29));
  }
  static bool decodeUplink(const uint8_t *b, size_t length, Frame &f) {
    if (length != FrameSize || b[0] != 2 || get16(b + 2) != Venue ||
        get16(b + 29) != crc16(b, 29)) return false;
    f.kind = Kind(b[1]); f.node = get16(b + 4);
    f.boot = get32(b + 6); f.reference = get32(b + 10);
    f.sequence = get16(b + 14); f.revision = get32(b + 16);
    f.state = b[20]; f.category = b[21]; f.flags = b[22];
    f.data = get16(b + 23); f.tag = get32(b + 25);
    if (f.category > 2 || (f.flags & ~3) || ((f.flags & 1) && f.data > 10000)) return false;
    switch (f.kind) {
      case Call: return table(f.node) && f.reference && f.category;
      case Poll: case Done: return table(f.node) && f.reference;
      case Applied: return table(f.node) && f.reference && f.state <= 2;
      case DeviceStatus: case Hello: return table(f.node);
      case StaffPoll: return staff(f.node);
      case StaffApplied:
        return staff(f.node) && f.reference && f.revision && f.state >= 1 && f.state <= 3;
      case StaffAccept: return staff(f.node) && f.reference && f.revision;
      default: return false;
    }
  }
  static void eventId(const Frame &f, char *text, size_t size) {
    snprintf(text, size, "%u.%lu.%lu.%u.%s", unsigned(f.node),
             (unsigned long)f.boot, (unsigned long)f.reference, unsigned(f.sequence), name(f.kind));
  }

  bool enqueueUsb(const char *line, bool expires = false) {
    const size_t length = strlen(line);
    if (upCount == QueueSize || length >= sizeof(up[0].bytes) - 1) {
      ++drops;
      return false;
    }
    UsbReply &entry = up[(upHead + upCount) % QueueSize];
    memcpy(entry.bytes, line, length);
    entry.bytes[length] = '\n';
    entry.size = length + 1; entry.sent = 0;
    entry.queued = nowMs(); entry.expires = expires;
    ++upCount;
    return true;
  }
  void popUsb() { upHead = (upHead + 1) % QueueSize; --upCount; }
  void flushUsb() {
    for (unsigned i = 0; i < 4 && upCount; ++i) {
      UsbReply &entry = up[upHead];
      if (!entry.sent && entry.expires && nowMs() - entry.queued >= WindowMs - TxGuardMs) {
        ++expired;
        popUsb();
        continue;
      }
      if (!Serial) return;
      const int space = Serial.availableForWrite();
      if (space <= 0) return;
      size_t count = entry.size - entry.sent;
      if (count > size_t(space)) count = size_t(space);
      entry.sent += Serial.write(reinterpret_cast<const uint8_t *>(entry.bytes + entry.sent), count);
      if (entry.sent != entry.size) return;
      popUsb();
    }
  }

  bool verifyAppliedTag(const Frame &f) const {
    if (!f.tag || (f.kind != Applied && f.kind != StaffApplied)) return true;
    for (const TagLink &link : tags) {
      const Frame &c = link.command;
      if (c.tag != f.tag) continue;
      return c.node == f.node && c.boot == f.boot && c.reference == f.reference &&
             c.revision == f.revision && c.state == f.state;
    }
    // After a gateway reset or cache eviction the PC still checks identity/revision.
    return true;
  }
  uint32_t tagFor(const char *uuid, const Frame &frame) {
    if (!uuid) return 0;
    for (TagLink &link : tags) {
      if (equal(link.uuid, uuid) && link.command.node == frame.node && link.command.boot == frame.boot) {
        return link.command.tag;
      }
    }
    TagLink &link = tags[nextTagSlot];
    nextTagSlot = (nextTagSlot + 1) % TagCount;
    link.command = frame;
    if (++nextTag == 0) ++nextTag;
    link.command.tag = nextTag;
    strcpy(link.uuid, uuid);
    return nextTag;
  }

  bool forwardUplink(const uint8_t *bytes, size_t length) {
    Frame f;
    if (!decodeUplink(bytes, length, f) || !verifyAppliedTag(f)) { ++rfRejected; return false; }
    ++rfIn;
    if (!Serial) { ++drops; return false; }
    Contact &contact = contacts[slot(f.node)];
    if (contact.active && contact.uplink.boot != f.boot) contact.active = false;

    // Durable correlation for retryable table events stays at the PC. Including a newly
    // learned UUID on CALL/DONE/HELLO retries would change the PC's fingerprint.
    const char *request = "null";
    char quoted[39];
    if (f.kind == Applied) {
      const TableLink &link = tableLinks[f.node - 1];
      if (link.request[0] && link.boot == f.boot && link.token == f.reference) {
        snprintf(quoted, sizeof(quoted), "\"%s\"", link.request);
        request = quoted;
      }
    }
    char id[72], payload[180] = "", line[512];
    eventId(f, id, sizeof(id));
    if (f.kind == Call) {
      snprintf(payload, sizeof(payload), "\"category\":\"%s\"", f.category == 1 ? "SERVICE" : "BILL");
    } else if (f.kind == Applied) {
      const char *led[] = {"OFF", "RED", "GREEN"};
      snprintf(payload, sizeof(payload), "\"led\":\"%s\",\"revision\":%lu", led[f.state], (unsigned long)f.revision);
    } else if (f.kind == StaffAccept || f.kind == StaffApplied) {
      snprintf(payload, sizeof(payload), "\"request_seq\":%lu,\"assignment_revision\":%lu",
               (unsigned long)f.reference, (unsigned long)f.revision);
      if (f.kind == StaffApplied) {
        const char *task[] = {"", "SHOWN", "ACCEPTED", "CLEARED"};
        size_t n = strlen(payload);
        snprintf(payload + n, sizeof(payload) - n, ",\"task\":\"%s\"", task[f.state]);
      }
    }
    if (f.flags || f.kind == DeviceStatus) {
      size_t n = strlen(payload);
      snprintf(payload + n, sizeof(payload) - n, "%s\"battery_low\":%s", n ? "," : "", f.flags & 2 ? "true" : "false");
      if (f.flags & 1) {
        n = strlen(payload);
        snprintf(payload + n, sizeof(payload) - n, ",\"battery_mv\":%u", unsigned(f.data));
      }
    }
    snprintf(line, sizeof(line), "{\"protocol_version\":2,\"venue_id\":%u,\"message_type\":\"%s\","
             "\"event_id\":\"%s\",\"node_id\":%u,\"boot_id\":%lu,\"call_token\":%lu,"
             "\"request_id\":%s,\"command_id\":null,\"payload\":{%s}}", unsigned(Venue),
             name(f.kind), id, unsigned(f.node), (unsigned long)f.boot,
             (unsigned long)(table(f.node) ? f.reference : 0), request, payload);
    if (!enqueueUsb(line, true)) return false;
    if (opensWindow(f.kind)) contact = Contact{f, nowMs(), ++nextGeneration, true};
    return true;
  }

  static const cJSON *member(const cJSON *object, const char *key) {
    return cJSON_GetObjectItemCaseSensitive(object, key);
  }
  static const char *string(const cJSON *object, const char *key) {
    return cJSON_GetStringValue(member(object, key));
  }
  static bool number(const cJSON *object, const char *key, uint32_t &value, uint32_t limit = UINT32_MAX) {
    const cJSON *field = member(object, key);
    if (!cJSON_IsNumber(field) || !(field->valuedouble >= 0 && field->valuedouble <= limit)) return false;
    value = uint32_t(field->valuedouble);
    return field->valuedouble == value;
  }
  static bool uuid(const char *text) {
    if (!text || strlen(text) != 36) return false;
    for (size_t i = 0; i < 36; ++i) {
      const char c = text[i];
      if (i == 8 || i == 13 || i == 18 || i == 23) {
        if (c != '-') return false;
      } else if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F'))) return false;
    }
    return true;
  }
  static bool optionalUuid(const cJSON *object, const char *key, const char *&value) {
    const cJSON *field = member(object, key);
    value = cJSON_GetStringValue(field);
    return !field || cJSON_IsNull(field) || uuid(value);
  }
  static uint16_t errorCode(const char *reason) {
    // 1..10, in this exact order. 255 is a valid unlisted PC reason.
    const char *reasons[] = {"wrong_venue", "unknown_node", "unknown_staff_device", "no_request_for_correlation",
                            "correlation_mismatch", "stale_device_status", "stale_assignment", "event_id_collision",
                            "unknown_command", "unknown_request"};
    for (uint16_t i = 0; i < sizeof(reasons) / sizeof(reasons[0]); ++i) if (equal(reason, reasons[i])) return i + 1;
    return 255;
  }
  static bool tableReply(const cJSON *root, const cJSON *payload, const Contact &window, Frame &f) {
    if (!table(f.node) || !number(root, "boot_id", f.boot) || !number(root, "call_token", f.reference) ||
        f.boot != window.uplink.boot || f.reference != window.uplink.reference ||
        !number(payload, "revision", f.revision)) return false;
    const char *led = string(payload, "led");
    if (equal(led, "OFF")) f.state = 0;
    else if (equal(led, "RED")) f.state = 1;
    else if (equal(led, "GREEN")) f.state = 2;
    else return false;
    const char *category = string(payload, "category");
    if (equal(category, "SERVICE")) f.category = 1;
    else if (equal(category, "BILL")) f.category = 2;
    else if (category || f.kind == CallReceipt) return false;
    return f.kind != DoneReceipt || f.state == 0;
  }
  static bool staffReply(const cJSON *payload, const Contact &window, Frame &f) {
    if (!staff(f.node)) return false;
    f.boot = window.uplink.boot;
    uint32_t data;
    if (f.kind == StaffStatus) {
      if (!number(payload, "open_tasks", data, UINT16_MAX)) return false;
    } else {
      if (!number(payload, "table_id", data, UINT16_MAX) || !data ||
          !number(payload, "request_seq", f.reference) || !f.reference ||
          !number(payload, "assignment_revision", f.revision) || !f.revision) return false;
      const char *category = string(payload, "category");
      const char *task = string(payload, "task");
      f.state = f.kind == Dispatch ? 1 : f.kind == AcceptReceipt ? 2 : 3;
      const char *tasks[] = {"", "SHOWN", "ACCEPTED", "CLEARED"};
      if (!equal(task, tasks[f.state])) return false;
      if (equal(category, "SERVICE")) f.category = 1;
      else if (equal(category, "BILL")) f.category = 2;
      else return false;
    }
    f.data = uint16_t(data);
    return true;
  }
  static bool errorReply(const cJSON *root, const cJSON *payload, const Contact &window, Frame &f) {
    char expected[72];
    eventId(window.uplink, expected, sizeof(expected));
    const char *reason = string(payload, "reason");
    if (!reason || !equal(string(root, "event_id"), expected)) return false;
    f.boot = window.uplink.boot;
    f.reference = window.uplink.reference;
    f.data = errorCode(reason);
    return true;
  }
  static bool withinWindow(const Contact &window, uint32_t now) {
    return window.active && now - window.opened < (WindowMs - TxGuardMs);
  }
  void commandAck(const Frame &f, const char *command) {
    char json[300];
    snprintf(json, sizeof(json), "{\"protocol_version\":2,\"venue_id\":%u,\"message_type\":\"COMMAND_ACK\","
             "\"event_id\":\"gw.%lu.%s.ACK\",\"node_id\":%u,\"boot_id\":%lu,\"command_id\":\"%s\",\"payload\":{}}",
             unsigned(Venue), (unsigned long)gatewayBoot, command, unsigned(f.node), (unsigned long)gatewayBoot, command);
    enqueueUsb(json);
  }
  bool acceptDownlink(const cJSON *root) {
    uint32_t version, venue, node;
    const cJSON *payload = member(root, "payload");
    if (!cJSON_IsObject(root) || !cJSON_IsObject(payload) ||
        !number(root, "protocol_version", version) || version != 2 ||
        !number(root, "venue_id", venue) || venue != Venue ||
        !number(root, "node_id", node, UINT16_MAX) || (!table(node) && !staff(node))) return false;
    const char *type = string(root, "message_type");
    const char *command, *request;
    if (!optionalUuid(root, "command_id", command) || !optionalUuid(root, "request_id", request)) return false;
    Frame f;
    f.node = uint16_t(node);
    const Kind kinds[] = {CallReceipt, SetStatus, DoneReceipt, Dispatch, AcceptReceipt, Cancel, StaffStatus, Error};
    for (Kind k : kinds) if (equal(type, name(k))) { f.kind = k; break; }
    if (!f.kind) return false;
    const Contact &window = contacts[slot(f.node)];
    if (!withinWindow(window, nowMs())) { ++expired; return false; }
    {
      char expected[72];
      eventId(window.uplink, expected, sizeof(expected));
      if (!equal(string(root, "event_id"), expected)) { ++expired; return false; }
    }
    f.sequence = window.uplink.sequence;
    bool ok;
    if (f.kind <= DoneReceipt) ok = tableReply(root, payload, window, f);
    else if (f.kind == Error) ok = !command && errorReply(root, payload, window, f);
    else ok = staffReply(payload, window, f);
    if (!ok || downCount == QueueSize) return false;
    if (f.kind <= DoneReceipt && request) {
      TableLink &link = tableLinks[f.node - 1];
      link.boot = f.boot; link.token = f.reference;
      strcpy(link.request, request);
    }
    f.tag = tagFor(command, f);
    down[(downHead + downCount) % QueueSize] = RadioReply{f, window.generation};
    ++downCount;
    if (command) commandAck(f, command);
    return true;
  }

  void sendOneRadioReply() {
    if (!downCount) return;
    const RadioReply reply = down[downHead];
    const Contact &window = contacts[slot(reply.frame.node)];
    const uint32_t now = nowMs();
    const bool live = window.generation == reply.generation && withinWindow(window, now);
    if (live && now - window.opened < SettleMs) return;
    downHead = (downHead + 1) % QueueSize;
    --downCount;
    if (!live) { ++expired; return; }
    uint8_t bytes[FrameSize];
    encode(reply.frame, bytes);
    const uint16_t node = reply.frame.node;
    const uint8_t addr[] = {0x50, 0x34, uint8_t(Venue), uint8_t(table(node) ? 1 : 2),
                            uint8_t(table(node) ? node : node - 100)};
    if (utActive) {
      memcpy(utPipe, addr, sizeof(utPipe));
      memcpy(utBytes, bytes, sizeof(utBytes));
      ++utSent;
      return;
    }
    if (!radioReady) { ++txFail; return; }
    radio.stopListening();
    radio.openWritingPipe(addr);
    const bool ack = radio.write(bytes, sizeof(bytes));
    radio.startListening();
    if (ack) ++txOK;
    else ++txFail;
  }

  void status() {
    char line[270];
    snprintf(line, sizeof(line), "STATUS FW=PBL4-GW-B-R01 RADIO=%s VENUE=%u CH=76 RF=31 USB=NDJSON2 WIN_MS=250 "
             "RF_IN=%lu RF_BAD=%lu USB_BAD=%lu WINDOW_DROP=%lu TX_ACK=%lu TX_FAIL=%lu QUEUE_DROP=%lu",
             radioReady && radio.isChipConnected() ? "OK" : "FAIL", unsigned(Venue),
             (unsigned long)rfIn, (unsigned long)rfRejected, (unsigned long)usbRejected, (unsigned long)expired,
             (unsigned long)txOK, (unsigned long)txFail, (unsigned long)drops);
    enqueueUsb(line);
  }
  void handleLine() {
    if (used && input[used - 1] == '\r') --used;
    if (!used) return;
    input[used] = '\0';
      if (equal(input, "PING")) {
        enqueueUsb("PONG PBL4-GW-B-R01");
        return;
      }
      if (equal(input, "STATUS")) {
        status();
        return;
      }
    cJSON *root = cJSON_ParseWithLengthOpts(input, used + 1, nullptr, true);
    if (!root || !acceptDownlink(root)) ++usbRejected;
    cJSON_Delete(root);
  }

  void readUsb() {
    if (used && !discard && nowMs() - lastByte >= PartialMs) {
      discard = true;
      ++usbRejected;
    }
    for (size_t i = 0; i < 512 && Serial.available(); ++i) {
      const int ch = Serial.read();
      if (ch < 0) return;
      if (ch == '\n') {
        if (!discard) handleLine();
        used = 0;
        discard = false;
      } else if (!discard) {
        if (used == UsbLimit || ch == 0) {
          discard = true;
          ++usbRejected;
        } else {
          input[used++] = char(ch);
          lastByte = nowMs();
        }
      }
    }
  }

  void readRadio() {
    for (size_t i = 0; i < 3 && radioReady && radio.available(); ++i) {
      const uint8_t length = radio.getDynamicPayloadSize();
      if (!length || length > 32) {
        ++rfRejected;
        radio.flush_rx();
        return;
      }
      uint8_t bytes[32];
      radio.read(bytes, length);
      forwardUplink(bytes, length);
    }
  }

  bool startRadio() {
    SPI.begin(4, 5, 6, 10);  // SCK, MISO, MOSI, CSN
    if (!radio.begin(&SPI)) return false;
    radio.setAddressWidth(5);
    radio.setChannel(76);
    if (!radio.setDataRate(RF24_1MBPS)) return false;
    radio.setPALevel(RF24_PA_LOW);
    radio.setCRCLength(RF24_CRC_16);
    radio.setAutoAck(true);
    radio.setRetries(3, 5);
    radio.enableDynamicPayloads();
    const uint8_t address[] = {0x50, 0x34, uint8_t(Venue), 0xC3, 0xA5};
    radio.openReadingPipe(1, address);
    radio.flush_rx();
    radio.flush_tx();
    radio.startListening();
    return radio.isChipConnected();
  }

  // UT-05 fixture: controlled clock and RF sink. Never call radio.write.
  void utReset() {
    utClock = 1000; utSent = 0;
    upHead = upCount = downHead = downCount = used = 0;
    rfIn = rfRejected = usbRejected = expired = txOK = txFail = drops = 0;
    nextGeneration = nextTagSlot = 0; discard = false;
    for (Contact &c : contacts) c = Contact{};
    for (TableLink &t : tableLinks) t = TableLink{};
    for (TagLink &t : tags) t = TagLink{};
    memset(utPipe, 0, sizeof(utPipe));
    memset(utBytes, 0, sizeof(utBytes));
  }
  Frame utCall() {
    Frame f{};
    f.kind = Call; f.node = 1; f.boot = 123; f.reference = 7;
    f.sequence = 1; f.category = 2;
    return f;
  }
  bool utIngress(const Frame &f) {
    uint8_t b[FrameSize]; encode(f, b);
    return forwardUplink(b, sizeof(b));
  }
  bool utRead(char *dest, size_t size) {
    if (!upCount || up[upHead].size > size) return false;
    const size_t n = up[upHead].size - 1;
    memcpy(dest, up[upHead].bytes, n); dest[n] = 0; popUsb();
    return true;
  }
  bool utDown(const char *line) {
    const uint32_t oldBad = usbRejected;
    const size_t oldDown = downCount;
    used = strlen(line);
    if (used > UsbLimit) { used = 0; return false; }
    memcpy(input, line, used + 1);
    handleLine(); used = 0;
    return usbRejected == oldBad && downCount == oldDown + 1;
  }
  void utReceipt(char *out, size_t size, const Frame &f, uint32_t boot,
                 uint32_t token, const char *overrideEvent = nullptr) {
    char id[72]; eventId(f, id, sizeof(id));
    snprintf(out, size,
      "{\"protocol_version\":2,\"venue_id\":1,\"message_type\":\"CALL_RECEIPT\","
      "\"event_id\":\"%s\",\"node_id\":%u,\"boot_id\":%lu,\"call_token\":%lu,"
      "\"request_id\":\"01234567-89ab-cdef-0123-456789abcdef\",\"command_id\":null,"
      "\"payload\":{\"category\":\"BILL\",\"led\":\"RED\",\"revision\":1,\"request_seq\":42}}",
      overrideEvent ? overrideEvent : id, unsigned(f.node),
      (unsigned long)boot, (unsigned long)token);
  }
  bool utCheckRF(uint16_t node, uint16_t seq, Kind kind, uint32_t boot, uint32_t ref) {
    const uint8_t tablePipe[5] = {0x50,0x34,0x01,0x01,0x01};
    const uint8_t staffPipe[5] = {0x50,0x34,0x01,0x02,0x01};
    const uint8_t *expected = node == 1 ? tablePipe : staffPipe;
    return memcmp(utPipe, expected, 5) == 0 && utBytes[0] == 2 &&
           utBytes[1] == kind && get16(utBytes + 2) == 1 &&
           get16(utBytes + 4) == node && get32(utBytes + 6) == boot &&
           get32(utBytes + 10) == ref && get16(utBytes + 14) == seq &&
           get16(utBytes + 29) == crc16(utBytes, 29);
  }
  void utResult(const char *id, bool ok, const char *expect, unsigned &passed, unsigned &total) {
    ++total; if (ok) ++passed;
    Serial.printf("UT05_CASE %s %s | expected: %s | observed RF_IN=%lu WINDOW_DROP=%lu USB_BAD=%lu RF_SINK=%lu\n",
                  id, ok ? "PASS" : "FAIL", expect, (unsigned long)rfIn,
                  (unsigned long)expired, (unsigned long)usbRejected, (unsigned long)utSent);
  }

 public:
  void ut04Result(const char *id,bool ok,const char *expect,unsigned &passed,unsigned &total) {
    ++total; if(ok) ++passed; Serial.printf("UT04_CASE %s %s | expected: %s | RF_IN=%lu RF_BAD=%lu USB_BAD=%lu RF_SINK=%lu\n",id,ok?"PASS":"FAIL",expect,(unsigned long)rfIn,(unsigned long)rfRejected,(unsigned long)usbRejected,(unsigned long)utSent);
  }
  void runUT04() {
    utActive=true;
    unsigned passed=0,total=0;
    bool ok;
    Frame f=utCall();
    char line[512], json[512], eid[72];
    uint8_t bytes[32];
    const uint8_t bill[31]={2,1,1,0,1,0,123,0,0,0,7,0,0,0,1,0,0,0,0,0,0,2,0,0,0,0,0,0,0,0xEC,0x53};
    const uint8_t service[31]={2,1,1,0,1,0,123,0,0,0,8,0,0,0,2,0,0,0,0,0,0,1,0,0,0,0,0,0,0,0x9D,0xD2};
    Serial.println("UT04_START | ESP32-C3 | RAW RF FIXTURES + RF SINK (no physical RF)");
    utReset();encode(f,bytes);
    ok=memcmp(bytes,bill,31)==0 && forwardUplink(bill,31) && utRead(line,sizeof(line)) &&
      strstr(line,"\"event_id\":\"1.123.7.1.CALL\"") && strstr(line,"\"category\":\"BILL\"") && strstr(line,"\"request_id\":null");
    f.reference=8;f.sequence=2;f.category=1;encode(f,bytes);
    ok=memcmp(bytes,service,31)==0 && forwardUplink(service,31) && utRead(line,sizeof(line)) &&
       strstr(line,"\"event_id\":\"1.123.8.2.CALL\"") && strstr(line,"\"category\":\"SERVICE\"") && ok;
    ut04Result("U04_01_CALL_VECTORS",ok,"independent BILL and SERVICE reference bytes, CRC and JSON",passed,total);
    utReset();ok=true;
    const Kind kinds[]={Poll,Done,Applied,DeviceStatus,Hello,StaffPoll,StaffApplied,StaffAccept};
    for (Kind k:kinds) {
      f=utCall(); f.kind=k; f.category=0;
      if(k==Applied){f.state=2;f.revision=2;}
      if(k==DeviceStatus){f.flags=3;f.data=2150;}
      if(k>=StaffPoll){f.node=101;f.reference=k==StaffPoll?0:42;f.revision=k==StaffPoll?0:1;f.state=k==StaffApplied?1:0;}
      eventId(f,eid,sizeof(eid));
      ok=utIngress(f)&&utRead(line,sizeof(line))&&strstr(line,eid)&&ok;
      if(k==DeviceStatus) ok=strstr(line,"\"battery_mv\":2150")&&strstr(line,"\"battery_low\":true")&&ok;
      if(k==Applied)ok=strstr(line,"\"led\":\"GREEN\"")&&strstr(line,"\"revision\":2")&&ok;
      if(k==StaffApplied||k==StaffAccept)ok=strstr(line,"\"request_seq\":42")&&strstr(line,"\"assignment_revision\":1")&&ok;
    }
    ut04Result("U04_02_UPLINK_TYPES",ok&&rfIn==8,"8 other supported uplink types and key payload fields",passed,total);
    utReset();f=utCall();encode(f,bytes);bytes[31]=0;
    ok=!forwardUplink(bytes,30)&&!forwardUplink(bytes,32);
    bytes[29]^=1;ok=!forwardUplink(bytes,31)&&ok;
    const uint8_t offsets[]={0,1,2,4,10,21,22};
    const uint8_t values[]={1,99,2,25,0,3,4};
    for(size_t i=0;i<sizeof(offsets);++i){
      encode(f,bytes);bytes[offsets[i]]=values[i];put16(bytes+29,crc16(bytes,29));
      ok=!forwardUplink(bytes,31)&&ok;
    }
    f.node=101;encode(f,bytes);ok=!forwardUplink(bytes,31)&&ok;
    ut04Result("U04_03_INVALID_RAW",ok&&rfRejected==11&&rfIn==0&&upCount==0,"30/32, CRC, version, kind, venue, ID, token, category, flags, role rejected",passed,total);
    utReset();f=utCall();f.node=24;f.boot=0xffffffffUL;f.reference=0xffffffffUL;f.sequence=65535;
    ok=utIngress(f)&&utRead(line,sizeof(line))&&strstr(line,"24.4294967295.4294967295.65535.CALL");
    f.kind=StaffPoll;f.node=102;f.reference=0;f.category=0;
    ok=utIngress(f)&&utRead(line,sizeof(line))&&strstr(line,"102.4294967295.0.65535.STAFF_POLL")&&ok;
    ut04Result("U04_04_MAX_IDS",ok,"table 24 and staff 102; uint32 and uint16 maximum IDs",passed,total);
    utReset();f=utCall();ok=utIngress(f);utClock=1010;
    utReceipt(json,sizeof(json),f,999,7);ok=!utDown(json)&&ok;
    utReceipt(json,sizeof(json),f,123,8);ok=!utDown(json)&&ok;
    utReceipt(json,sizeof(json),f,123,7,"1.123.7.0.CALL");ok=!utDown(json)&&ok;
    Frame other=f;other.node=2;utReceipt(json,sizeof(json),other,123,7);ok=!utDown(json)&&ok;
    utReceipt(json,sizeof(json),f,123,7);ok=utDown(json)&&ok;sendOneRadioReply();
    ok=ok&&usbRejected==4&&utSent==1&&utCheckRF(1,1,CallReceipt,123,7);
    ut04Result("U04_05_REPLY_CORRELATION",ok,"4 wrong IDs rejected; valid receipt encoded on table pipe",passed,total);
    utReset();f=utCall();ok=utIngress(f);utClock=1010;
    // Known command tag binds subsequent APPLIED to the same revision/state/identity.
    const char *tagged="{\"protocol_version\":2,\"venue_id\":1,\"message_type\":\"CALL_RECEIPT\",\"event_id\":\"1.123.7.1.CALL\",\"node_id\":1,\"boot_id\":123,\"call_token\":7,\"request_id\":\"01234567-89ab-cdef-0123-456789abcdef\",\"command_id\":\"11234567-89ab-cdef-0123-456789abcdef\",\"payload\":{\"category\":\"BILL\",\"led\":\"RED\",\"revision\":1,\"request_seq\":42}}";
    ok=utDown(tagged)&&ok;sendOneRadioReply();
    Frame a=f;a.kind=Applied;a.state=1;a.revision=1;a.tag=get32(utBytes+25);a.sequence=2;
    ok=a.tag!=0&&ok; a.revision=0;ok=!utIngress(a)&&ok; a.revision=1;
    a.reference=8;ok=!utIngress(a)&&ok;a.reference=7;
    ok=utIngress(a)&&ok&&rfRejected==2;
    ut04Result("U04_06_KNOWN_TAG",ok,"wrong known-tag revision/token rejected; matching APPLIED accepted",passed,total);
    Serial.printf("UT04_SUMMARY %u/%u %s\n",passed,total,passed==total?"PASS":"FAIL");
    utReset();utActive=false;
  }

  void runUT05() {
    utActive = true;
    unsigned passed = 0, total = 0;
    char json[512], a[512], b[512];
    bool ok;
    Frame f = utCall();
    Serial.println("UT05_GATEWAY_B4 START | ESP32-C3 | CONTROLLED_CLOCK + RF_SINK");
    Serial.println("UT05_NOTE RF_SINK is simulated; not physical RF ACK or measured latency.");

    // 1. Identical CALL retry must retain the same PC event and JSON fingerprint.
    utReset();
    ok = utIngress(f) && utRead(a, sizeof(a)) &&
         strstr(a, "\"event_id\":\"1.123.7.1.CALL\"") &&
         strstr(a, "\"request_id\":null");
    utClock = 1010;
    utReceipt(json, sizeof(json), f, 123, 7);
    ok = utDown(json) && ok; sendOneRadioReply();
    ok = utSent == 1 && ok;
    utClock = 2000;
    ok = utIngress(f) && utRead(b, sizeof(b)) && strcmp(a, b) == 0 && ok;
    if (ok) Serial.println("UT05_RETRY_ID 1.123.7.1.CALL -> 1.123.7.1.CALL; identical JSON");
    utResult("01_RETRY_IDENTITY", ok, "RF_IN=2; same event_id and full JSON", passed, total);

    // 2. Gateway may not create a receipt on behalf of the PC.
    utReset(); ok = utIngress(f);
    utClock = 1100; sendOneRadioReply();
    utClock = 1400; sendOneRadioReply();
    ok = ok && downCount == 0 && utSent == 0 && upCount == 1;
    utResult("02_NO_PC_NO_RECEIPT", ok, "no downlink without PC reply", passed, total);

    // 3. Respect the settle time, echo sequence and choose the table pipe.
    utReset(); ok = utIngress(f);
    utReceipt(json, sizeof(json), f, 123, 7); ok = utDown(json) && ok;
    utClock = 1002; sendOneRadioReply();
    ok = utSent == 0 && downCount == 1 && ok;
    utClock = 1003; sendOneRadioReply();
    ok = utSent == 1 && downCount == 0 && utCheckRF(1,1,CallReceipt,123,7) && ok;
    utResult("03_SETTLE_TABLE_PIPE", ok, "hold at 2ms; send at 3ms; pipe 50 34 01 01 01", passed, total);

    // 4. 250 ms listen window minus 15 ms guard: 234ms valid.
    utReset(); ok = utIngress(f);
    utReceipt(json, sizeof(json), f, 123, 7);
    utClock = 1234; ok = utDown(json) && ok; sendOneRadioReply();
    ok = utSent == 1 && utCheckRF(1,1,CallReceipt,123,7) && ok;
    utResult("04_WINDOW_234MS", ok, "accepted at 234ms", passed, total);

    // 5. 235ms and 250ms rejected.
    utReset(); ok = utIngress(f); utReceipt(json, sizeof(json), f, 123, 7);
    utClock = 1235; ok = !utDown(json) && ok;
    utClock = 1250; ok = !utDown(json) && ok; sendOneRadioReply();
    ok = expired == 2 && usbRejected == 2 && utSent == 0 && downCount == 0 && ok;
    utResult("05_LATE_REPLY_DROP", ok, "235/250ms rejected; WINDOW_DROP=2", passed, total);

    // 6. Queued at 234ms, expired before send at 235ms.
    utReset(); ok = utIngress(f); utReceipt(json, sizeof(json), f, 123, 7);
    utClock = 1234; ok = utDown(json) && ok;
    utClock = 1235; sendOneRadioReply();
    ok = expired == 1 && downCount == 0 && utSent == 0 && ok;
    utResult("06_QUEUED_REPLY_EXPIRES", ok, "stale queued downlink dropped", passed, total);

    // 7. Retry opens a new generation even if the event_id is identical.
    utReset(); ok = utIngress(f); utReceipt(json, sizeof(json), f, 123, 7);
    utClock = 1010; ok = utDown(json) && ok;
    utClock = 2000; ok = utIngress(f) && ok;
    utClock = 2003; sendOneRadioReply();
    ok = expired == 1 && utSent == 0 && downCount == 0 && ok;
    ok = utDown(json) && ok; sendOneRadioReply();
    ok = utSent == 1 && utCheckRF(1,1,CallReceipt,123,7) && ok;
    utResult("07_RETRY_GENERATION", ok, "old queue dropped; new reply allowed", passed, total);

    // 8. Reject wrong token, boot, stale event ID and wrong node.
    utReset(); ok = utIngress(f); utClock = 1010;
    utReceipt(json, sizeof(json), f, 999, 7); ok = !utDown(json) && ok;
    utReceipt(json, sizeof(json), f, 123, 8); ok = !utDown(json) && ok;
    utReceipt(json, sizeof(json), f, 123, 7, "1.123.7.0.CALL"); ok = !utDown(json) && ok;
    Frame other = f; other.node = 2;
    utReceipt(json, sizeof(json), other, 123, 7); ok = !utDown(json) && ok; sendOneRadioReply();
    ok = usbRejected == 4 && utSent == 0 && downCount == 0 && ok;
    utResult("08_CORRELATION_FILTER", ok, "USB_BAD=4; no RF send", passed, total);

    // 9. Table and staff windows overlap independently, correct downlink pipes.
    utReset(); ok = utIngress(f);
    Frame staffPoll{}; staffPoll.kind = StaffPoll; staffPoll.node = 101;
    staffPoll.boot = 456; staffPoll.sequence = 22;
    utClock = 1005; ok = utIngress(staffPoll) && ok;
    utClock = 1010; utReceipt(json, sizeof(json), f, 123, 7); ok = utDown(json) && ok;
    const char *dispatch =
      "{\"protocol_version\":2,\"venue_id\":1,\"message_type\":\"DISPATCH\","
      "\"event_id\":\"101.456.0.22.STAFF_POLL\",\"node_id\":101,\"boot_id\":456,\"call_token\":0,"
      "\"request_id\":\"01234567-89ab-cdef-0123-456789abcdef\",\"command_id\":null,"
      "\"payload\":{\"category\":\"BILL\",\"task\":\"SHOWN\",\"table_id\":1,"
      "\"request_seq\":42,\"assignment_revision\":1}}";
    ok = utDown(dispatch) && ok; sendOneRadioReply();
    ok = utSent == 1 && utCheckRF(1,1,CallReceipt,123,7) && ok;
    sendOneRadioReply();
    ok = utSent == 2 && utCheckRF(101,22,Dispatch,456,42) &&
         get16(utBytes + 23) == 1 && get32(utBytes + 16) == 1 && ok;
    utResult("09_TABLE_STAFF_ISOLATION", ok, "table pipe 50 34 01 01 01; staff 50 34 01 02 01", passed, total);

    Serial.printf("UT05_SUMMARY %u/%u %s\n", passed, total, passed == total ? "PASS" : "FAIL");
    utReset(); utActive = false;
  }

  void begin() {
    gatewayBoot = esp_random();
    nextTag = gatewayBoot;
    Serial.setRxBufferSize(1024);
    Serial.setTxBufferSize(4096);
    Serial.setTxTimeoutMs(2);
    Serial.begin(115200);
    // Prime hardware CDC with an empty line, which the PC parser ignores.
    Serial.write(reinterpret_cast<const uint8_t *>("\n"), 1);
    radioReady = startRadio();
  }

  void tick() {
    const uint32_t now = nowMs();
    const bool connected = bool(Serial);
    if (connected) {
      usbPresent = true;
      lastUsbConnected = now;
    } else if (usbPresent && now - lastUsbConnected >= UsbDropMs) {
      usbPresent = false;
      used = 0;
      discard = false;
      upCount = downCount = 0;
      for (Contact &contact : contacts) contact = Contact{};
      Serial.write(reinterpret_cast<const uint8_t *>("\n"), 1);
    }
    readRadio();
    readUsb();
    sendOneRadioReply();
    flushUsb();
  }
};

Gateway gateway;
void setup() {
  Serial.setRxBufferSize(1024);
  Serial.setTxBufferSize(4096);
  Serial.begin(115200);
}
void loop() {
  static char command[32];
  static size_t pos = 0;
  while (Serial.available()) {
    const int c = Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      command[pos] = 0;
      if (strcmp(command, "RUN04") == 0) gateway.runUT04();
      else if (strcmp(command, "RUN") == 0 || strcmp(command, "RUN05") == 0) gateway.runUT05();
      else if (strcmp(command, "PING") == 0) Serial.println("UT05_GATEWAY_B4 READY");
      else Serial.println("UT commands: PING, RUN04, RUN05 (RUN aliases RUN05)");
      pos = 0;
    } else if (c >= 0 && pos < sizeof(command)-1) command[pos++] = char(c);
  }
  delay(1);
}
