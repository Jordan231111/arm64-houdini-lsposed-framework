// External Android diagnostic. No engine offsets, code writes or APK dependency.
#include <algorithm>
#include <charconv>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <dirent.h>
#include <fcntl.h>
#include <fstream>
#include <iostream>
#include <poll.h>
#include <signal.h>
#include <sstream>
#include <stdexcept>
#include <string>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>
#include <vector>
#ifndef SNAPSHOT_TEST_HOLD_MS
#define SNAPSHOT_TEST_HOLD_MS 0
#endif
namespace {
using Clock=std::chrono::steady_clock;
struct Descriptor {
    int value{-1};
    explicit Descriptor(int fd):value(fd) {}
    ~Descriptor(){if(value>=0) close(value);}
    Descriptor(const Descriptor&)=delete;
};
void require(bool condition,const char* message) { if(!condition) throw std::runtime_error(message); }
std::uint64_t number(const std::string& text,int base=10) {
    std::uint64_t value{};
    auto [end,error]=std::from_chars(text.data(),text.data()+text.size(),value,base);
    require(error==std::errc{}&&end==text.data()+text.size(),"Invalid integer in request");
    return value;
}
std::string read_file(const std::string& path) {
    std::ifstream input(path); require(bool(input),"Process metadata became unavailable");
    std::ostringstream value; value<<input.rdbuf(); return value.str();
}
std::uint64_t start_ticks(const std::string& path) {
    const auto text=read_file(path); const auto close=text.rfind(')');
    require(close!=std::string::npos,"Invalid process identity");
    std::istringstream fields(text.substr(close+2)); std::string item;
    for(unsigned i=0;i<20;++i) require(bool(fields>>item),"Incomplete process identity");
    return number(item);
}
struct Status { char state{}; unsigned tracer{},uid{},tgid{}; };
Status status(const std::string& path) {
    std::istringstream input(read_file(path)); std::string line; Status out;
    while(std::getline(input,line)) {
        std::istringstream field(line); std::string key; field>>key;
        if(key=="State:") field>>out.state;
        if(key=="TracerPid:") field>>out.tracer;
        if(key=="Uid:") field>>out.uid;
        if(key=="Tgid:") field>>out.tgid;
    }
    require(out.state&&out.tgid,"Incomplete task status"); return out;
}
std::vector<unsigned> threads(const std::string& path) {
    DIR* dir=opendir(path.c_str()); require(dir!=nullptr,"Could not enumerate target threads");
    std::vector<unsigned> result;
    while(auto* entry=readdir(dir)) {
        if(entry->d_name[0]=='.') continue;
        unsigned value{}; const auto length=std::strlen(entry->d_name);
        const auto parsed=std::from_chars(entry->d_name,entry->d_name+length,value);
        if(parsed.ec==std::errc{}&&parsed.ptr==entry->d_name+length&&value) result.push_back(value);
    }
    closedir(dir);
    require(!result.empty()&&result.size()<=4096,"Invalid thread count");
    std::sort(result.begin(),result.end()); return result;
}
bool alive(int pidfd) {
    pollfd item{pidfd,POLLIN,0};
    return poll(&item,1,0)==0;
}
// The watchdog owns both signals, uses a stable pidfd and resumes on parent
// death/pipe closure or its two-second ceiling. It does not share the parent's
// process group, so an interrupted shell cannot strand the application.
struct StopWindow {
    int release_fd{-1}; pid_t watchdog{-1}; bool finished{},resumed{};
    explicit StopWindow(int pidfd) {
        int ready[2],release[2];
        require(pipe2(ready,O_CLOEXEC)==0,"Could not create readiness pipe");
        if(pipe2(release,O_CLOEXEC)!=0) { close(ready[0]);close(ready[1]);throw std::runtime_error("Could not create release pipe"); }
        watchdog=fork();
        if(watchdog<0) { for(int fd:{ready[0],ready[1],release[0],release[1]}) close(fd);throw std::runtime_error("Could not start resume watchdog"); }
        if(watchdog==0) {
            setpgid(0,0);
            signal(SIGINT,SIG_IGN); signal(SIGTERM,SIG_IGN); signal(SIGHUP,SIG_IGN); signal(SIGPIPE,SIG_IGN);
            close(ready[0]); close(release[1]);
            const bool stopped=syscall(SYS_pidfd_send_signal,pidfd,SIGSTOP,nullptr,0)==0;
            const char value=stopped?'1':'0';
            const auto sent=write(ready[1],&value,1); close(ready[1]);
            if(stopped&&sent==1) { pollfd item{release[0],POLLIN|POLLHUP,0}; poll(&item,1,2000); }
            const bool restored=!stopped||syscall(SYS_pidfd_send_signal,pidfd,SIGCONT,nullptr,0)==0;
            close(release[0]); _exit(restored?0:2);
        }
        close(ready[1]); close(release[0]); release_fd=release[1];
        pollfd item{ready[0],POLLIN|POLLHUP,0}; char value{};
        const bool signaled=poll(&item,1,1000)>0&&read(ready[0],&value,1)==1&&value=='1';
        close(ready[0]);
        if(!signaled) { finish();throw std::runtime_error("Could not stop the intended application"); }
    }
    bool finish() {
        if(finished) return resumed;
        finished=true;
        if(release_fd>=0) { close(release_fd);release_fd=-1; }
        int value{}; pid_t waited;
        do { waited=waitpid(watchdog,&value,0); } while(waited<0&&errno==EINTR);
        resumed=waited==watchdog&&WIFEXITED(value)&&WEXITSTATUS(value)==0; return resumed;
    }
    ~StopWindow(){finish();}
};
struct Bytes { char kind; std::uint64_t address; std::vector<unsigned char> expected; };
bool mapped_as(const std::string& maps,const Bytes& request) {
    std::istringstream lines(maps); std::string line;
    while(std::getline(lines,line)) {
        std::istringstream fields(line);std::string extent,permissions;fields>>extent>>permissions;
        const auto split=extent.find('-'); if(split==std::string::npos||permissions.size()<3) continue;
        const auto low=number(extent.substr(0,split),16),high=number(extent.substr(split+1),16);
        if(request.address>=low&&request.address<high&&request.expected.size()<=high-request.address)
            return permissions[0]=='r'&&(request.kind!='X'||permissions[2]=='x')&&(request.kind!='R'||permissions[1]!='w');
    }
    return false;
}
struct ThreadIdentity { unsigned tid; std::uint64_t ticks; };
}
int main(int argc,char** argv) {
    bool valid=false,resumed=false,quiescent=false; std::string error;
    unsigned count{},checked{}; long long elapsed{};
    try {
        require(argc==4,"Usage: verify_snapshot PID START_TICKS MANIFEST");
        const auto raw_pid=number(argv[1]); const auto expected_start=number(argv[2]);
        require(raw_pid>1&&raw_pid<=2147483647&&expected_start,"Invalid application identity");
        const auto pid=static_cast<unsigned>(raw_pid); const auto path="/proc/"+std::to_string(pid);
        std::vector<Bytes> requests; std::vector<ThreadIdentity> witnesses;
        std::ifstream manifest(argv[3]); require(bool(manifest),"Cannot open manifest");
        std::string line; std::size_t total{};
        while(std::getline(manifest,line)) {
            require(line.size()<=300,"Manifest line is too long");
            std::istringstream fields(line);std::string kind,a,b,extra;
            require(bool(fields>>kind>>a>>b)&&!(fields>>extra),"Invalid manifest row");
            if(kind=="T") {
                const auto tid=number(a); require(tid>0&&tid<=2147483647&&witnesses.size()<64,"Invalid witness thread");
                witnesses.push_back({static_cast<unsigned>(tid),number(b)});
            } else if(kind=="B"||kind=="X"||kind=="R") {
                require(!b.empty()&&b.size()<=256&&b.size()%2==0&&requests.size()<512,"Invalid comparison extent");
                Bytes request{kind[0],number(a,16),{}};
                for(std::size_t offset=0;offset<b.size();offset+=2) request.expected.push_back(number(b.substr(offset,2),16));
                require(request.address<INT64_MAX-request.expected.size(),"Comparison address overflow");
                total+=request.expected.size(); require(total<=65536,"Manifest exceeds comparison budget");
                requests.push_back(std::move(request));
            } else throw std::runtime_error("Unknown manifest row");
        }
        require(!requests.empty()&&!witnesses.empty(),"Expected byte comparisons and a thread witness");
        Descriptor process(static_cast<int>(syscall(SYS_pidfd_open,pid,0)));
        require(process.value>=0,"pidfd_open unavailable or target absent");
        require(alive(process.value)&&start_ticks(path+"/stat")==expected_start,"Process identity changed");
        const auto owner=status(path+"/status");
        require(owner.tgid==pid&&owner.uid>=10000,"Only Android application thread-group leaders are accepted");
        for(auto tid:threads(path+"/task")) {
            const auto state=status(path+"/task/"+std::to_string(tid)+"/status");
            require(!state.tracer&&state.state!='T'&&state.state!='t',"Target already stopped or traced; its state was preserved");
        }
        Descriptor memory(open((path+"/mem").c_str(),O_RDONLY|O_CLOEXEC));
        require(memory.value>=0,"Cannot open target memory");
        require(alive(process.value)&&start_ticks(path+"/stat")==expected_start,"Process changed before checkpoint");
        StopWindow stop(process.value); const auto begin=Clock::now();
        auto in_budget=[&]{return Clock::now()-begin<std::chrono::milliseconds(500);};
        try {
            std::vector<unsigned> stopped;
            while(in_budget()) {
                stopped=threads(path+"/task"); bool all=true;
                for(auto tid:stopped) {
                    const auto state=status(path+"/task/"+std::to_string(tid)+"/status");
                    require(!state.tracer,"A debugger took ownership during checkpoint");
                    all=all&&state.state=='T';
                }
                if(all) {quiescent=true;break;} usleep(1000);
            }
            require(quiescent,"Not every application thread stopped within the deadline"); count=stopped.size();
            std::cerr<<"SNAPSHOT_STOPPED helper="<<getpid()<<" watchdog="<<stop.watchdog<<'\n'<<std::flush;
            if constexpr(SNAPSHOT_TEST_HOLD_MS>0) usleep(SNAPSHOT_TEST_HOLD_MS*1000);
            for(const auto& witness:witnesses)
                require(start_ticks(path+"/task/"+std::to_string(witness.tid)+"/stat")==witness.ticks,"Captured thread identity changed");
            const auto maps=read_file(path+"/maps");
            for(const auto& request:requests) {
                require(in_budget()&&alive(process.value),"Checkpoint deadline elapsed or target exited");
                require(mapped_as(maps,request),"Mapping permissions or extent changed");
                std::vector<unsigned char> current(request.expected.size());
                require(pread(memory.value,current.data(),current.size(),request.address)==static_cast<ssize_t>(current.size()),"Memory became unreadable");
                require(current==request.expected,"A captured byte identity changed"); ++checked;
            }
            require(threads(path+"/task")==stopped&&alive(process.value),"Thread group changed during checkpoint");
            for(auto tid:stopped) require(status(path+"/task/"+std::to_string(tid)+"/status").state=='T',"Checkpoint stop was interrupted");
            require(in_budget(),"Checkpoint deadline elapsed"); valid=true;
        } catch(const std::exception& failure) {error=failure.what();}
        elapsed=std::chrono::duration_cast<std::chrono::microseconds>(Clock::now()-begin).count();
        resumed=stop.finish();
        require(resumed,"Resume watchdog reported failure");
        require(alive(process.value)&&start_ticks(path+"/stat")==expected_start,"Target exited after checkpoint");
        require(status(path+"/status").state!='T',"Target remains stopped after release");
    } catch(const std::exception& failure) {valid=false;error=failure.what();}
    std::cout<<"{\"schema\":1,\"valid\":"<<(valid?"true":"false")<<",\"quiescent\":"<<(quiescent?"true":"false")
             <<",\"resumed\":"<<(resumed?"true":"false")<<",\"threads\":"<<count<<",\"comparisons\":"<<checked
             <<",\"checkpointMicros\":"<<elapsed<<",\"error\":\""<<error<<"\"}\n";
    return valid?0:1;
}
