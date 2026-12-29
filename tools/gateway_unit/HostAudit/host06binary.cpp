#include "../Code/Gateway_UT06/Gateway_UT06.ino"
int main(){
 setup();
 std::string line;
 // Each host command is a hex chunk of actual USB input, or W ms.
 // Run loops between chunks and return the simulated output terminated by marker.
 while(std::getline(std::cin,line)){
   if(line.rfind("W ",0)==0)fakeMs+=std::stoi(line.substr(2));
   else if(line=="BOOT"){ return 0; }
   else for(size_t i=0;i+1<line.size();i+=2)Serial.in+=(char)std::stoi(line.substr(i,2),nullptr,16);
   for(int k=0;k<40;++k)loop();
   std::cout<<Serial.out<<"__END__\n"<<std::flush;Serial.out.clear();
 }
}
