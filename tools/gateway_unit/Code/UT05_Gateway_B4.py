#!/usr/bin/env python3
"""PBL4 UT05 Gateway B4. Python 3.12 + pyserial 3.5.
selftest: UT05_Gateway_B4.ino; RF disconnected is OK.
rf: unmodified GatewayFull.ino + isolated table 1. Dashboard OFF.
Do not run rf on a live venue or production database.
"""
import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import time
import serial


class Failure(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise Failure(reason)


class Bench:
    def __init__(self, port, log):
        self.port, self.log = port, log
        self.t0 = time.monotonic()
        self.pending = bytearray()
        self.ser = None

    def note(self, msg):
        line = f"[{time.monotonic()-self.t0:8.3f}s] {msg}"
        print(line, flush=True)
        self.log.write(line+"\n")
        self.log.flush()

    def send(self, msg):
        self.note("PC > "+msg)
        self.ser.write((msg+"\n").encode())

    def read(self):
        if b"\n" not in self.pending:
            self.pending.extend(self.ser.read(max(1, min(self.ser.in_waiting, 4096))))
        if b"\n" not in self.pending:
            return ""
        raw, _, remain = self.pending.partition(b"\n")
        self.pending = bytearray(remain)
        line = raw.decode("utf-8", errors="replace").rstrip("\r")
        if line:
            self.note("GW > "+line)
        return line

    def wait(self, predicate, seconds, why):
        deadline = time.monotonic()+seconds
        while time.monotonic() < deadline:
            line = self.read()
            if line and predicate(line):
                return line
        raise Failure(why)

    def handshake(self, expected):
        for _ in range(4):
            self.send("PING")
            try:
                self.wait(lambda s: s.startswith(expected), 2, "No PING")
                return
            except Failure:
                pass
        raise Failure("Wrong sketch / COM port, or ESP32-C3 did not answer PING")

    def status(self):
        self.send("STATUS")
        line = self.wait(lambda s: s.startswith("STATUS "), 3, "No STATUS")
        return dict(re.findall(r"([A-Z_]+)=([^\s]+)", line))

    @staticmethod
    def call(line):
        if not line.startswith("{"):
            return None
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            return None
        if not isinstance(msg, dict):
            return None
        if (msg.get("protocol_version")==2 and msg.get("venue_id")==1
                and msg.get("message_type")=="CALL" and msg.get("node_id")==1):
            return msg
        return None

    def selftest(self):
        self.handshake("UT05_GATEWAY_B4 READY")
        self.send("RUN")
        seen = {}
        deadline = time.monotonic()+15
        while time.monotonic() < deadline:
            line = self.read()
            m = re.match(r"UT05_CASE (\S+) (PASS|FAIL)\b", line)
            if m:
                seen[m[1]]=m[2]
            if line.startswith("UT05_SUMMARY "):
                require(line=="UT05_SUMMARY 9/9 PASS", line)
                require(len(seen)==9 and all(v=="PASS" for v in seen.values()),
                        "Incomplete case log; retry with new revision")
                self.note("RESULT CONTROLLED_GATEWAY_LOGIC PASS (9/9; NOT real RF)")
                return
        raise Failure("No UT05_SUMMARY from fixture")

    def rf(self):
        self.handshake("PONG PBL4-GW-B-R01")
        before = self.status()
        require(before.get("RADIO")=="OK" and before.get("VENUE")=="1" and
                before.get("CH")=="76" and before.get("RF")=="31", "RF config not OK")
        keys = ("RF_IN","WINDOW_DROP","USB_BAD","TX_ACK","TX_FAIL")
        require(all(k in before for k in keys), "Missing STATUS counters")
        self.note("BENCH ONLY: table 1 synchronized idle; dashboard, staff, other tables OFF.")
        self.note("Hold SERVICE or BILL for 5 seconds NOW. Do not press again.")
        first = self.call(self.wait(lambda s: self.call(s) is not None, 60, "No table 1 CALL"))
        retry = self.call(self.wait(lambda s: self.call(s) is not None, 8, "No retry CALL"))
        require(first==retry, "Retry changed JSON event identity or payload")
        self.note("CHECK RETRY_IDENTITY PASS event_id="+str(retry["event_id"]))

        # Delay after HOST receipt (not a precision measurement of RF open time).
        # The table retry interval is about 1 s. Abort if another CALL is seen.
        t = time.monotonic()+0.35
        while time.monotonic()<t:
            require(self.call(self.read()) is None, "New CALL appeared during delay; abort injection")
        category=retry.get("payload",{}).get("category")
        require(category in ("SERVICE","BILL"), "Invalid category")
        response={"protocol_version":2,"venue_id":1,"message_type":"CALL_RECEIPT",
                  "event_id":retry["event_id"],"node_id":retry["node_id"],
                  "boot_id":retry["boot_id"],"call_token":retry["call_token"],
                  "request_id":"01234567-89ab-cdef-0123-456789abcdef","command_id":None,
                  "payload":{"category":category,"led":"RED","revision":1,"request_seq":1}}
        self.note("Inject TEST-only receipt deliberately late (>=350 ms after host received retry).")
        self.send(json.dumps(response,separators=(",",":")))
        after=self.status()
        delta={k:int(after[k])-int(before[k]) for k in keys}
        self.note("STATUS_DELTA "+json.dumps(delta,sort_keys=True))
        require(delta["RF_IN"]>=2, "RF_IN must record at least 2 arrivals")
        require(delta["WINDOW_DROP"]>=1 and delta["USB_BAD"]>=1, "Late rejection not confirmed")
        require(delta["TX_ACK"]==0 and delta["TX_FAIL"]==0, "Unexpected real RF transmit attempt")
        self.note("RESULT RF_RETRY_AND_LATE_DROP PASS (real uplink; no downlink attempt)")
        self.note("Use normal dashboard B4 with isolated DB for end-to-end timing.")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=("selftest","rf"))
    p.add_argument("port",help="ESP32-C3 port e.g. COM8")
    p.add_argument("--log",required=True,type=Path,help="New evidence file; no overwrite")
    args=p.parse_args()
    args.log.parent.mkdir(parents=True,exist_ok=True)
    try:
        log=args.log.open("x",encoding="utf-8")
    except FileExistsError:
        print("Log exists. Choose next revision R02/R03.")
        return 2
    with log:
        b=Bench(args.port,log)
        b.note(f"PBL4 UT05 B4 | {datetime.now().astimezone().isoformat()} | mode={args.mode} port={args.port} baud=115200")
        try:
            with serial.Serial(args.port,115200,timeout=0.04,write_timeout=2) as ser:
                b.ser=ser; time.sleep(2); ser.reset_input_buffer()
                if args.mode=="selftest":
                    b.selftest()
                else:
                    b.rf()
            return 0
        except KeyboardInterrupt:
            b.note("RESULT ABORTED")
            return 130
        except (Failure,serial.SerialException,OSError,KeyError,ValueError) as exc:
            b.note("RESULT FAIL_OR_BLOCKED: "+str(exc))
            return 1

if __name__=="__main__":
    raise SystemExit(main())
