#pragma once
#include <cstdint>
#define RF24_1MBPS 0
#define RF24_PA_LOW 0
#define RF24_CRC_16 0
struct RF24{
 RF24(int,int,int){}bool begin(void*){return true;}bool isChipConnected(){return true;}
 void setAddressWidth(int){}void setChannel(int){}bool setDataRate(int){return true;}void setPALevel(int){}void setCRCLength(int){}void setAutoAck(bool){}void setRetries(int,int){}void enableDynamicPayloads(){}void openReadingPipe(int,const uint8_t*){}void flush_rx(){}void flush_tx(){}void startListening(){}void stopListening(){}void openWritingPipe(const uint8_t*){}bool write(const uint8_t*,size_t){return true;}bool available(){return false;}uint8_t getDynamicPayloadSize(){return 31;}void read(uint8_t*,size_t){}
};
