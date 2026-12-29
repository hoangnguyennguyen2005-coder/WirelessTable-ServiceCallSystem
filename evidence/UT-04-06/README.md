# Gateway unit tests · 29 December 2026

The isolated gateway is the unit under test. A PC driver supplies USB messages and the fixture records outgoing frames at an RF sink. These tests do not demonstrate over-air delivery or a WebApp commit.

| Test | Decision | Evidence and interpretation |
| --- | --- | --- |
| UT04 | PASS on host | [6/6 codec cases](../UT04/UT04_Host_R02.log) cover reference frames, invalid inputs, maximum IDs and known-tag checks. [R01](../UT04/UT04_R01.log) is the Python reference. |
| UT05 | PASS on ESP32-C3 | [9/9 controlled cases](../UT05/UT05_R01_Logic.log) show stable retry identity, correct routing and rejection at 235 ms. The earlier 10.8 s endpoint failure remains open for UT03/IT03. |
| UT06 | PASS on ESP32-C3 USB | [R03B 5/5](../UT06/UT06_R03B_USB_20261229_164656_573474.log) passed routing, framing, rejection, correlation and simulated same-boot cleanup. [R04](../UT06/UT06_R04_USB_Reconnect.log) passed physical reconnect after reboot on the earlier fixture. |

## UT06 evidence

The PC and ESP32-C3 agreed on both lengths before LF and both CRCs. The gateway accepted 4096 bytes (7549), rejected 4097 (B19A) and timed out an unfinished 277-byte line (756E) after more than 2 s. USB_BAD rose from 0 to 2 while RF_SINK stayed at 7. Neither invalid input produced a downlink. Case 04 rejected mismatched and expired replies. Case 05 cleared active contacts with BOOT unchanged, rejected sequence 21 and accepted 22.

[Sketch](../../tools/gateway_unit/Code/Gateway_UT06_R03B/Gateway_UT06_R03B.ino) and [driver](../../tools/gateway_unit/Code/UT06_R03B.py) match the source hashes recorded by the driver. See the [run guide](../../tools/gateway_unit/README.txt). GatewayFull was not changed or validated by this run.

[Earlier R03](../UT06/UT06_R03_USB.log) stopped when sequence 17 reached the sink after a 4097-byte payload. The old log lacks the MCU byte count. R04 rejected stale sequence 31 and accepted fresh sequence 32 after reboot. Download R03 and R04 as UTF-16 LE. [Host 5/5](../UT06/UT06_Host_R03.log) used simulated USB.

## Archived November runs

| Test | Logs | What the results show |
| --- | --- | --- |
| [UT-04](../UT-04/) | [RF codec host](../UT-04/UT04_B_Gateway_Codec_Host_Rerun.log), [COM8 USB filtering](../UT-04/UT04_R01_COM8_USB_Filter_2026-11-26.log), [PC standalone](../UT-04/UT04_PC_Standalone_2026-11-26.log) | The host codec matched 31-byte reference frames and rejected bad inputs (28/28). The gateway rejected 5/5 invalid USB replies. PC checks passed 4/4. Full endpoint coverage remains pending. |
| [UT-05](../UT-05/) | [Pro Mini host trace](../UT-05/UT05_B_Table_Host_Trace_Extract.log), [PC standalone](../UT-05/UT05_PC_Standalone_2026-11-26.log) | The Pro Mini retry kept the same ID and received a reply at 4.010 s, within 5 s. Its loss indication took 10.8 s against a 10 s limit, so row 3 failed. The separate PC simulation passed 6/6. |
| [UT-06](../UT-06/) | [COM8 USB bench](../UT-06/UT06_R01_COM8_USB_Bench_2026-11-26.log), [R01 gateway host](../UT-06/UT06_B_R01_Gateway_Host_Rerun.log), [PC standalone](../UT-06/UT06_PC_Standalone_2026-11-26.log) | The physical USB bench passed 10/10, including split/joined frames, 4096/4097-byte limits and COM reopen. Host checks passed 13/13 and PC checks passed 4/4. The full live bridge test is blocked. |

The extracted files record their source lines. The [complete PC run](PBL4_UT04-06_PC_Standalone.log) and [complete COM8 capture](PBL4_UT04-06_R01_20261126_132505_453776.log) provide the original context.
