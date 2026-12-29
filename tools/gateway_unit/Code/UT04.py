"""python UT04.py  - use only on an isolated bench."""
import binascii, json, struct, sys, time

def pack(k=1,n=1,b=123,ref=7,seq=1,rev=0,state=0,cat=2,flags=0,data=0,tag=0):
    raw=struct.pack("<BBHHIIHIBBBHI",2,k,1,n,b,ref,seq,rev,state,cat,flags,data,tag)
    return raw+struct.pack("<H",binascii.crc_hqx(raw,65535))

def valid(x):
    if len(x)!=31 or x[0]!=2 or x[2:4]!=b"\1\0" or x[21]>2:
        return False
    if binascii.crc_hqx(x[:29],65535)!=int.from_bytes(x[29:],"little"):
        return False
    n=int.from_bytes(x[4:6],"little")
    return (1<=n<=24 and x[1] in (1,2,3,4,5,6,16,17,18)) or (
        n in (101,102) and x[1] in (8,9,10,24,25,26,27))

x=pack()
assert valid(x) and x.hex().endswith("ec53")
assert pack(ref=8,seq=2,cat=1).hex().endswith("9dd2")
assert valid(pack(n=24,b=2**32-1,ref=2**32-1,seq=65535))
assert not any(map(valid,[x[:-1],x+b"x",x[:-1]+b"x",pack(n=101),pack(cat=3)]))
print("UT-04 reference OK",x.hex())
