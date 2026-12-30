#!/usr/bin/env python3
"""Observe pinned Houdini entry publication, retirement and block release events.

Requires the separately installed Frida Python client/server. This diagnostic never
ships in the APK. Entries are current observations, not executable address leases.
"""
import argparse,hashlib,json,shlex,subprocess,time,uuid
from pathlib import Path
from elf_utils import ElfImage
from live_jit import process_start

class LiveRegistry:
    def __init__(self,device,pid,ranges,seeds=(),profile=None,max_entries=16384,image_proof=()):
        import frida
        self.device=device;self.pid=pid;self.session=None;self.script=None;self.port=None
        self.events=[];self.detached=None;self.closed=False;self.sequence=0
        self.coverage_error=None;self.observer_id=uuid.uuid4().hex
        self.identity={'device':device,'pid':pid,
            'bootId':self.root('cat','/proc/sys/kernel/random/boot_id').decode().strip(),
            'processStart':process_start(self.root('cat',f'/proc/{pid}/stat').decode())}
        try:
            self.port=self.adb('forward','tcp:0','tcp:27042').stdout.decode().strip()
            remote=frida.get_device_manager().add_remote_device('127.0.0.1:'+self.port)
            self.session=remote.attach(pid)
            self.session.on('detached',self._detached)
            agent=(Path(__file__).with_name('jit_lifecycle_agent.js')).read_bytes()
            self.script=self.session.create_script(agent.decode())
            self.script.on('message',self._message);self.script.load()
            if process_start(self.root('cat',f'/proc/{pid}/stat').decode())!=self.identity['processStart']:
                raise ValueError('Process changed during agent transport setup')
            selected=profile or Path(__file__).parent/'profiles/houdini-9534e5d5-cache.json'
            profile_bytes=Path(selected).read_bytes()
            self.identity.update(agentSha256=hashlib.sha256(agent).hexdigest(),profileSha256=hashlib.sha256(profile_bytes).hexdigest())
            self.started=self.script.exports_sync.start({'observerId':self.observer_id,'profile':json.loads(profile_bytes),
                'ranges':ranges,'seeds':list(seeds),'maxEntries':max_entries,'imageProof':list(image_proof)})
            if process_start(self.root('cat',f'/proc/{pid}/stat').decode())!=self.identity['processStart']:
                raise ValueError('Process changed while installing observer')
        except Exception:
            self.close();raise
    def adb(self,*args,check=True):
        return subprocess.run(['adb','-s',self.device,*map(str,args)],capture_output=True,timeout=30,check=check)
    def root(self,*args):return self.adb('exec-out','su','-c',shlex.join(map(str,args))).stdout
    def _message(self,message,data):
        if len(self.events)>=100000:
            self.coverage_error='Host event buffer exceeded its bound'
            return
        if message.get('type')=='error':self.coverage_error=message.get('description','Agent error')
        payload=message.get('payload',{})
        if message.get('type')=='send':
            sequence=payload.get('sequence')
            if payload.get('observerId')!=self.observer_id or sequence!=self.sequence+1:
                self.coverage_error='Observer event identity or sequence changed'
            else:self.sequence=sequence
            if payload.get('kind')=='error':self.coverage_error=payload.get('error','Observer error')
        self.events.append({'receivedUnixNs':time.time_ns(),'message':message})
    def _detached(self,reason,crash=None):
        self.detached={'reason':str(reason),'crash':str(crash) if crash else None}
        self.events.append({'receivedUnixNs':time.time_ns(),'message':{'type':'send','payload':{'kind':'process-detached',**self.detached}}})
    def snapshot(self):
        if self.closed:return {'running':False,'valid':False,'closed':True}
        if self.detached:return {'running':False,'valid':False,'detached':self.detached}
        if self.coverage_error:return {'running':False,'valid':False,'broken':True,'error':self.coverage_error}
        return self.script.exports_sync.snapshot()
    def lookup(self,guest,map_kind=0):
        if self.closed:return {'valid':False,'reason':'observer-closed'}
        if self.detached:return {'valid':False,'reason':'process-detached'}
        if self.coverage_error:return {'valid':False,'reason':'event-coverage-lost'}
        return self.script.exports_sync.lookup(guest,map_kind)
    def token(self,token):
        if self.closed:return {'valid':False,'reason':'observer-closed'}
        if self.detached:return {'valid':False,'reason':'process-detached'}
        if self.coverage_error:return {'valid':False,'reason':'event-coverage-lost'}
        return self.script.exports_sync.token(token)
    def scan(self):
        if self.closed or self.detached or self.coverage_error:raise RuntimeError('Observer coverage is unavailable')
        return self.script.exports_sync.scan()
    def close(self):
        result={'stopped':self.script is None}
        self.closed=True
        if self.script:
            try:result=self.script.exports_sync.stop()
            except Exception as error:result['error']=str(error)
            try:self.script.unload()
            except Exception as error:result['unloadError']=str(error)
            self.script=None
        if self.session:
            try:self.session.detach()
            except Exception as error:result['detachError']=str(error)
            self.session=None
        if self.port:
            try:
                removed=self.adb('forward','--remove','tcp:'+self.port,check=False)
                if removed.returncode:result['forwardError']='Could not remove owned ADB forwarding'
                else:self.port=None
            except Exception as error:result['forwardError']=str(error)
        return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--device',required=True);p.add_argument('--pid',type=int,required=True)
    p.add_argument('--guest-base',type=lambda value:int(value,0),required=True)
    p.add_argument('--guest-elf',type=Path,required=True);p.add_argument('--capture',type=Path)
    p.add_argument('--range',dest='selected_ranges',action='append',default=[],metavar='RVA:LENGTH',
                   help='Observe only this executable guest interval; repeat up to 64 times')
    p.add_argument('--seconds',type=int,default=30);p.add_argument('--max-entries',type=int,default=16384)
    p.add_argument('--scan-seconds',type=int,default=60,help='Separate startup scan deadline (1..120 seconds)')
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    if a.pid<1 or not 1<=a.seconds<=600 or not 1<=a.scan_seconds<=120:p.error('Require a PID and bounded scan/observation intervals')
    work=a.output.resolve();work.mkdir(parents=True,exist_ok=False)
    image=ElfImage(a.guest_elf)
    ranges=[{'start':hex(a.guest_base+s.va),'end':hex(a.guest_base+s.va+s.memsz)} for s in image.segments if s.flags&1]
    if a.selected_ranges:
        selected=[]
        for spec in a.selected_ranges:
            fields=spec.split(':')
            if len(fields)!=2:p.error('Each --range must be RVA:LENGTH')
            offset,length=map(lambda value:int(value,0),fields)
            if offset<0 or length<1 or not any(s.flags&1 and s.va<=offset and offset+length<=s.va+s.memsz for s in image.segments):
                p.error('Each --range must fit a guest executable segment')
            selected.append({'start':hex(a.guest_base+offset),'end':hex(a.guest_base+offset+length)})
        ranges=selected
    note=image.sections['.note.gnu.build-id']
    proof=[{'address':hex(a.guest_base),'bytes':image.data[:64].hex()},
           {'address':hex(a.guest_base+note[3]),'bytes':image.span(note[4],note[5]).hex()}]
    seeds=[]
    if a.capture:
        captured=json.loads(a.capture.read_text())
        if captured.get('pid')!=a.pid or captured.get('device')!=a.device or not captured.get('usable'):
            raise ValueError('Capture is not from this live target')
        seeds=list({e['recordAddress']:e for e in captured['events'] if e.get('verified') and e['resolution']==3}.values())
    registry=None;cursor=0;result={'schema':1,'passed':False,'scope':'Observed entry mappings and native lifecycle events; no continuing address lease',
                          'guestElfSha256':hashlib.sha256(image.data).hexdigest(),'ranges':ranges}
    try:
        registry=LiveRegistry(a.device,a.pid,ranges,seeds,max_entries=a.max_entries,image_proof=proof)
        result['identity']=registry.identity;result['started']=registry.started
        if a.capture and (captured['bootId']!=registry.identity['bootId'] or captured['processStart']!=registry.identity['processStart']):
            raise ValueError('Captured process lifetime ended')
        scan_begin=time.monotonic();scan_end=scan_begin+a.scan_seconds;end=None;cursor=0;complete=False
        next_status=0
        with (work/'events.jsonl').open('w',encoding='utf-8') as events:
            while (end is None or time.monotonic()<end) and not registry.detached:
                if not complete:
                    complete=registry.scan().get('complete',False)
                    if complete:
                        result['scanSeconds']=time.monotonic()-scan_begin
                        end=time.monotonic()+a.seconds
                    elif time.monotonic()>=scan_end:raise RuntimeError('Initial map scan exceeded its separate deadline')
                # Keep status publication separate from the lossless event stream.
                # Large initial maps need many scan batches, not a full sampled
                # revalidation/JSON rewrite after every batch.
                if time.monotonic()>=next_status:
                    snapshot=registry.snapshot()
                    temporary=work/'active.tmp';temporary.write_text(json.dumps(snapshot,indent=2)+'\n');temporary.replace(work/'active.json')
                    if snapshot.get('broken'):raise RuntimeError('Observer reported a coverage error')
                    next_status=time.monotonic()+.25
                batch_end=len(registry.events)
                while cursor<batch_end:events.write(json.dumps(registry.events[cursor])+'\n');cursor+=1
                events.flush()
                if registry.coverage_error:raise RuntimeError(registry.coverage_error)
                time.sleep(.1 if complete else .01)
            result['final']=registry.snapshot();result['initialScanComplete']=complete
            result['passed']=complete and result['final'].get('running',False) and not result['final'].get('broken',False)
            if not result['passed']:result['error']='Incomplete scan or observer/process lifetime ended'
    except KeyboardInterrupt:result.update(interrupted=True,passed=False)
    except Exception as error:result['error']=str(error)
    finally:
        if registry:
            result['cleanup']=registry.close();result['events']=registry.events
            if registry.coverage_error:result.update(passed=False,error=registry.coverage_error)
            if not result['cleanup'].get('stopped') or any(key in result['cleanup'] for key in ['error','unloadError','detachError','forwardError']):
                result.update(passed=False,error=result.get('error','Observer cleanup did not complete'))
            result['closed']=registry.snapshot()
            temporary=work/'active.tmp';temporary.write_text(json.dumps(result['closed'],indent=2)+'\n');temporary.replace(work/'active.json')
            with (work/'events.jsonl').open('a',encoding='utf-8') as events:
                while cursor<len(registry.events):events.write(json.dumps(registry.events[cursor])+'\n');cursor+=1
        (work/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'passed':result['passed'],'events':len(result.get('events',[])),'error':result.get('error')}))
    return 0 if result['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
