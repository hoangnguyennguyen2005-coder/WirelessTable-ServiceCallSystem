import sys,subprocess,time,collections
sys.path.insert(0,'../Code')
import Run_Gateway_UT as t
p=subprocess.Popen(['./host06binary'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,bufsize=1)
class Sim(t.Link):
    def __init__(self): self.q=collections.deque()
    def transaction(self,line):
        p.stdin.write(line+'\n');p.stdin.flush()
        while True:
            s=p.stdout.readline().strip()
            if s=='__END__':break
            if s:self.q.append(s)
    def write(self,b):self.transaction(b.hex())
    def silence(self,t=.2):
        self.transaction('W '+str(int(t*1000)))
        while self.q:
            assert not self.take().startswith("RF_SINK ")
    def take(self):return self.q.popleft() if self.q else ''
l=Sim()
def sleep(t):l.transaction('W '+str(int(t*1000)))
time.sleep=sleep
try:t.cases(l)
finally:p.terminate()
