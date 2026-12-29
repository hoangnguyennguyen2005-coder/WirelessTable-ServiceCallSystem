PBL4 | Nguyên | UT04–UT06, revised isolated scope
=================================================
One device under test: ESP32-C3 gateway. PC + USB is a test instrument.
No table Pro Mini, staff Pro Mini, OLED, motor, WebApp, production database,
or second RF transceiver is needed. RF vectors and RF sink replace endpoints.
The existing nRF24 on the gateway can remain wired, but fixture transmits
nothing over RF. Actual range, ACK, device LEDs/polls and PC durable commit
belong in the respective IT/AT or owner UT. Never upload fixture to demo unit
and leave it there: restore GatewayFull after the last UT.
 
Baseline GatewayFull.ino is byte-identical to the previous B4 source.
Gateway_UT04_05 adds UT04 to the previously executed UT05 controlled fixture;
UT05's 9 cases are unchanged. Gateway_UT06 derives from GatewayFull: RF ingress
injection, virtual RF window clock, RF sink, test connection-state input.
Real USB parser uses actual elapsed time; host-audit mode simulates Serial/time.
Host audit uses C++17 and system cJSON; not an Arduino/ESP32 compilation.
 
1. Extract ZIP and open PowerShell in Code. Run:
   py -3.12 -m pip install pyserial
   py -3.12 -m serial.tools.list_ports -v
   Choose actual port (below COM8). Arduino IDE: ESP32C3 Dev Module;
   USB CDC On Boot Enabled; RF24 1.6.2; 115200 baud. Close Serial Monitor
   and all other processes using COM8 before the Python tests.
 
2. UT04: upload Gateway_UT04_05/Gateway_UT04_05.ino.
   py -3.12 Run_Gateway_UT.py 04 COM8 2>&1 | Tee-Object ..\Evidence\UT04\UT04_R02_ESP32.log
   Expected UT04_SUMMARY 6/6 PASS:
   (1) exact BILL/SERVICE vectors, (2) 8 other uplink types,
   (3) malformed RF data, (4) maximum node/boot/token/sequence,
   (5) wrong transaction/recipient + correct reply, (6) known tag binding.
   This is protocol codec/validator, not over-air RF. Host audit passed 6/6.
 
3. UT05: same sketch, no wiring or reflash:
   py -3.12 Run_Gateway_UT.py 05 COM8 2>&1 | Tee-Object ..\Evidence\UT05\UT05_R02_ESP32.log
   Expected UT05_SUMMARY 9/9 PASS (already measured on ESP32 on Dec 26,
   rerun optional for fresh evidence). Check stable event ID for identical
   retry, no PC reply => no RF sink, settle 3 ms, valid at 234 ms,
   reject >=235 ms (250 ms window minus 15 ms TX guard), queue expiration,
   retry generation, correlation and independent table/staff windows.
   These are logic deadlines under controlled clock; actual 5 s/10 s
   registration/contact deadlines belong to table behavior and IT.
 
4. UT06: upload Gateway_UT06/Gateway_UT06.ino.
   py -3.12 Run_Gateway_UT.py 06 COM8 2>&1 | Tee-Object ..\Evidence\UT06\UT06_R03_USB.log
   Expected UT06_LOGIC_USB_SUMMARY 5/5 PASS:
   valid table/staff/DONE frames, split and joined NDJSON, 4096 B accepted,
   4097 B rejected, actual parser partial timeout, absent/expired/wrong/replayed
   replies suppressed, logic cleanup and same-boot recovery with link-state stub.
   No actual Radio TX or production PC commit in this fixture.
   Then execute physical USB recovery separately:
   py -3.12 Run_Gateway_UT.py 06-reconnect COM8 2>&1 | Tee-Object ..\Evidence\UT06\UT06_R04_USB_Reconnect.log
   When prompted, physically unplug USB, wait >=5 s, reconnect, then Enter.
   Expected UT06_PHYSICAL_USB_RECONNECT PASS. Boot ID may change if USB
   also powers board; save video showing physical cable and conditions.
   Same-boot disconnect branch covered separately by controlled link input.
   If actual COM becomes different, record and rerun with current COM.
   UT06 final PASS after both physical runs succeed. Prior R02 USB subset
   PASS retained, prior R01 failure retained. Host 5/5 is only simulated USB.
 
5. Restore GatewayFull/GatewayFull.ino. Only now resume integration tests.
   Optional local SPI check on actual wired gateway with GatewayFull:
   Serial Monitor 115200 New Line, STATUS -> RADIO=OK. No peer required.
   It proves chip detection, not delivery/latency. Do not require real RF for
   codec or scheduler unit tests.
 
HostAudit reproduction (Linux, g++ C++17, cJSON shared library):
   cd HostAudit
   g++ -std=c++17 -I. host04.cpp -l:libcjson.so.1 -o host04
   ./host04
   g++ -std=c++17 -I. host06binary.cpp -l:libcjson.so.1 -o host06binary
   python3 host06test.py
HostAudit logs are clearly labelled as host; never claim physical RF or USB
from these logs. Actual ESP32 compilation / runs of revised sketches pending.
