"""Isolated ESP32-C3 gateway tests. Python 3.12 + pyserial; no WebApp or peer device."""
import sys, hashlib, platform
from pathlib import Path
import argparse, binascii, json, re, struct, time
from datetime import datetime

def say(*args): print(datetime.now().astimezone().isoformat(timespec="milliseconds"),*args,flush=True)
def check(ok,msg):
    if not ok: raise RuntimeError(msg)

class Link:
    def __init__(self,port):
        import serial
        self.s=serial.Serial(port=None,baudrate=115200,timeout=.05,write_timeout=3)
        self.s.dtr=True;self.s.rts=False;self.s.port=port;self.pending=bytearray()
        try:
            self.s.open();time.sleep(1.6);self.s.reset_input_buffer()
        except Exception:
            self.s.close();raise
    def write(self,b):
        say("PC >",b[:360].decode("ascii",errors="replace"),f"[{len(b)} bytes]")
        check(self.s.write(b)==len(b),"partial host write")
    def line(self,s): self.write(s.encode("ascii")+b"\n")
    def take(self):
        self.pending.extend(self.s.readline())
        if b"\n" not in self.pending:return ""
        raw,_,rest=self.pending.partition(b"\n");self.pending=bytearray(rest)
        s=raw.decode("ascii",errors="replace").strip()
        if s:say("GW >",s)
        return s
    def expect(self,pred,t=5):
        end=time.monotonic()+t
        while time.monotonic()<end:
            s=self.take()
            if s and pred(s):return s
        raise RuntimeError("response timeout")
    def silence(self,t=.2):
        end=time.monotonic()+t
        while time.monotonic()<end:
            s=self.take()
            check(not s.startswith("RF_SINK "),"premature/unwanted RF sink")
    def stats(self):
        self.line("TEST STATS")
        s=self.expect(lambda v:v.startswith("UT06_STATS "))
        return {k:int(v) if v.isdigit() else v for k,v in re.findall(r"(\w+)=(\w+)",s)}
    def waitok(self,cmd,expected):
        self.line(cmd);self.expect(lambda v:v==expected)
    def reset(self):self.waitok("TEST RESET","UT06_RESET OK")
    def close(self):
        try:self.s.close()
        except OSError:pass

def uplink(kind=1,node=1,boot=123,token=7,seq=1,cat=2):
    b=struct.pack("<BBHHIIHIBBBHI",2,kind,1,node,boot,token,seq,0,0,cat,0,0,0)
    return b+struct.pack("<H",binascii.crc_hqx(b,65535))

def contact(link,seq=1,staff=False,kind=1,cat=2):
    if staff:kind,node,boot,token,cat=8,101,456,0,0
    else:node,boot,token=1,123,7
    raw=uplink(kind,node,boot,token,seq,cat)
    link.line("TEST RX "+raw.hex())
    m=json.loads(link.expect(lambda v:v.startswith("{")))
    name={1:"CALL",2:"STATUS_POLL",3:"DONE",8:"STAFF_POLL"}[kind]
    check(m["event_id"]==f"{node}.{boot}.{token}.{seq}.{name}" and m["node_id"]==node and m["boot_id"]==boot and m["call_token"]==token,"uplink identity")
    if kind==1:check(m["payload"]["category"]==("BILL" if cat==2 else "SERVICE"),"category")
    link.waitok("TEST ADV 3","UT06_ADV OK")
    return dict(protocol_version=2,venue_id=1,message_type="STAFF_STATUS" if staff else "DONE_RECEIPT" if kind==3 else "CALL_RECEIPT",event_id=m["event_id"],node_id=node,boot_id=boot,call_token=token,request_id=None if staff else "01234567-89ab-cdef-0123-456789abcdef",command_id=None,payload={"open_tasks":0} if staff else {"category":"BILL" if cat==2 else "SERVICE","led":"OFF" if kind==3 else "RED","revision":3 if kind==3 else 1,"request_seq":42})

def encode(msg):return json.dumps(msg,separators=(",",":")).encode("ascii")
def sink(link,seq,node=1,kind=16,cat=2):
    s=link.expect(lambda v:v.startswith("RF_SINK "))
    _,pipe,h=s.split();b=bytes.fromhex(h)
    check(len(b)==31 and binascii.crc_hqx(b[:29],65535)==int.from_bytes(b[29:],"little"),"RF sink CRC/length")
    check(b[0]==2 and b[1]==kind and int.from_bytes(b[4:6],"little")==node and int.from_bytes(b[14:16],"little")==seq,"wrong RF sink correlation")
    check(pipe==("5034010201" if node==101 else "5034010101"),"wrong RF sink pipe")
    check(int.from_bytes(b[2:4],"little")==1 and int.from_bytes(b[6:10],"little")== (456 if node==101 else 123),"wrong venue/boot")
    if node==1:check(int.from_bytes(b[10:14],"little")==7 and b[21]==cat and b[20]==(0 if kind==18 else 1) and int.from_bytes(b[16:20],"little")== (3 if kind==18 else 1),"wrong token/category/LED/revision")
    return b

def report(link,payload,expected):
    expected_crc=binascii.crc_hqx(payload,65535)
    s=link.expect(lambda v:v.startswith("UT06_RX "))
    a=re.fullmatch(r"UT06_RX LEN=(\d+) CRC=([0-9A-F]{4}) RESULT=(\w+)",s)
    check(a,"bad diagnostic response")
    size,crc,result=a.groups()
    say(f"CHECK PC_LEN={len(payload)} MCU_LEN={size} PC_CRC={expected_crc:04X} MCU_CRC={crc} RESULT={result}")
    check(int(size)==len(payload) and int(crc,16)==expected_crc,"RX_MISMATCH: check USB transport, queue or byte loss; cannot certify boundary")
    check(result==expected,"unexpected parser result "+result+" (expected "+expected+")")

def cases(link):
    link.waitok("TEST VERSION","UT06_R03B LIMIT=4096 RX_REQUEST=8192")
    link.reset()
    m=contact(link,11);link.write(encode(m)+b"\n");sink(link,11)
    m=contact(link,12,staff=True);link.write(encode(m)+b"\n");sink(link,12,101,27)
    m=contact(link,13,kind=3);link.write(encode(m)+b"\n");sink(link,13,kind=18)
    say("PASS 01 table CALL, staff POLL, DONE; correlated uplink USB and RF sink")
    before=link.stats();m=contact(link,14,cat=1);b=encode(m)
    link.write(b[:39]);link.silence(.12);link.write(b[39:]+b"\n");sink(link,14,cat=1)
    m=contact(link,15);b=encode(m)+b"\n";link.write(b+b);sink(link,15);sink(link,15)
    m=contact(link,16);payload=encode(m).ljust(4096);link.write(payload+b"\n");report(link,payload,"ACCEPT");sink(link,16)
    after=link.stats();check(after["RF_SINK"]==before["RF_SINK"]+4 and after["USB_BAD"]==before["USB_BAD"],"split/join/max count");say("PASS 02 split, joined, 4096 bytes")
    before=link.stats();m=contact(link,17);payload=encode(m).ljust(4097);link.write(payload+b"\n");report(link,payload,"OVERSIZE");link.silence()
    mid=link.stats();check(mid["USB_BAD"]==before["USB_BAD"]+1 and mid["RF_SINK"]==before["RF_SINK"],"4097 must cause exactly one error and no sink")
    m=contact(link,18);b=encode(m);link.write(b[:112]);link.silence(2.3);link.write(b[112:]+b"\n");report(link,b,"TIMEOUT");link.silence()
    after=link.stats();check(after["USB_BAD"]==before["USB_BAD"]+2 and after["RF_SINK"]==before["RF_SINK"],"oversize or real parser partial timeout");say("PASS 03 4097 rejected, partial timeout >2 s")
    before=link.stats();old=contact(link,19);link.waitok("TEST ADV 250","UT06_ADV OK");link.silence()
    after=link.stats();check(after["RF_SINK"]==before["RF_SINK"],"invented receipt")
    link.write(encode(old)+b"\n");link.silence()
    current=contact(link,20)
    for key,val in [("venue_id",2),("node_id",2),("boot_id",999),("call_token",8),("event_id",old["event_id"])]:
        link.write(encode(dict(current,**{key:val}))+b"\n")
    link.silence();link.write(encode(current)+b"\n");sink(link,20)
    after=link.stats();check(after["USB_BAD"]==before["USB_BAD"]+6 and after["RF_SINK"]==before["RF_SINK"]+1,"wrong/stale reply filter")
    say("PASS 04 absent PC reply, expired reply and wrong recipient/replay")
    old=contact(link,21);before=link.stats()
    link.waitok("TEST LINK DOWN","UT06_LINK DOWN");time.sleep(.15)
    a=link.stats();check(a["ACTIVE"]==0 and a["DOWN"]==0 and a["LINK"]=="DOWN" and a["RF_SINK"]==before["RF_SINK"],"same-boot link cleanup")
    link.waitok("TEST LINK UP","UT06_LINK UP");time.sleep(.05)
    link.write(encode(old)+b"\n");link.silence()
    new=contact(link,22);link.write(encode(new)+b"\n");sink(link,22)
    a=link.stats();check(a["BOOT"]==before["BOOT"] and a["RF_SINK"]==before["RF_SINK"]+1 and a["LINK"]=="UP","recovery same boot")
    say("PASS 05 simulated CDC link-state transition; physical reconnect separate")
    say("UT06_LOGIC_USB_SUMMARY 5/5 PASS (RF sink; virtual RF time)")


def main():
    p=argparse.ArgumentParser(description="Run UT06 R03B on ESP32-C3 USB")
    p.add_argument("port",nargs="?",default="COM8")
    args=p.parse_args()
    root=Path(__file__).resolve().parent
    target=root.parent/"Evidence"/"UT06"
    target.mkdir(parents=True,exist_ok=True)
    name="UT06_R03B_USB_"+datetime.now().strftime("%Y%m%d_%H%M%S_%f")+".log"
    log=target/name
    print("Evidence:",log,flush=True)
    global say
    with log.open("x",encoding="utf-8") as dest:
        def both(*args):
            line=" ".join([datetime.now().astimezone().isoformat(timespec="milliseconds"),*map(str,args)])
            print(line,file=dest,flush=True)
            print(line,flush=True)
        say=both
        l=None
        try:
            say("UT06 R03B | ESP32-C3 USB |",args.port,"115200 | Python",platform.python_version())
            for path in [Path(__file__),root/"Gateway_UT06_R03B"/"Gateway_UT06_R03B.ino"]:
                say("Local source SHA256",path.name,hashlib.sha256(path.read_bytes()).hexdigest())
            l=Link(args.port)
            cases(l)
        except (Exception,KeyboardInterrupt) as exc:
            say("FAIL/INCONCLUSIVE",repr(exc))
            return 1
        finally:
            if l:l.close()
    return 0
if __name__=="__main__":sys.exit(main())
