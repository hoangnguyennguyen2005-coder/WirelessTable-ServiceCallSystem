#pragma once
#include <cstdint>
#include <cstddef>
#include <cstdio>
#include <cstring>
#include <cstdlib>
#include <string>
#include <iostream>
inline uint32_t fakeMs=0;
inline uint32_t millis(){return fakeMs;}
inline void delay(int n){fakeMs+=n;}
struct FakeSerial{
 bool connected=true;
 std::string in,out;
 void setRxBufferSize(int){}void setTxBufferSize(int){}void setTxTimeoutMs(int){}void begin(int){}
 operator bool()const{return connected;}
 int availableForWrite(){return 4096;}
 size_t write(const uint8_t *p,size_t n){out.append((const char*)p,n);return n;}
 int available(){return in.size();}
 int read(){if(in.empty())return -1;auto n=(unsigned char)in[0];in.erase(0,1);return n;}
 void println(const char* s){std::puts(s);}
 template<class...T> void printf(const char* s,T... args){std::printf(s,args...);}
};
inline FakeSerial Serial;
