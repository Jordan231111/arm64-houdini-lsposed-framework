#!/usr/bin/env python3
"""Exercise the optional JIT registry in an explicitly selected installed application.

Restarts the named application. Never changes its code or data. Frida is an
external test dependency, and the same generic driver accepts any guest ELF.
"""
import argparse,hashlib,json,re,shlex,subprocess,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'))
from elf_utils import ElfImage
from jit_lifecycle import LiveRegistry

def main():
    if not __debug__:raise SystemExit('Acceptance requires assertions')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--device',required=True);p.add_argument('--package',required=True)
    p.add_argument('--guest-library',required=True);p.add_argument('--guest-elf',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--restart-target',action='store_true',required=True)
    a=p.parse_args()
    if not re.fullmatch(r'[\w.]+',a.package):p.error('Invalid package')
    work=a.output.resolve();work.mkdir(parents=True,exist_ok=False)
    result={'passed':False,'package':a.package,'device':a.device,'elfSha256':hashlib.sha256(a.guest_elf.read_bytes()).hexdigest()}
    observer=None;image=ElfImage(a.guest_elf)
    def adb(*args,check=True):return subprocess.run(['adb','-s',a.device,*map(str,args)],capture_output=True,timeout=40,check=check).stdout
    def root(*args):return adb('exec-out','su','-c',shlex.join(map(str,args)))
    def launch():
        activity=adb('shell','cmd','package','resolve-activity','--brief',a.package).decode().splitlines()[-1]
        if not activity.startswith(a.package+'/'):raise ValueError('Unexpected Activity')
        adb('shell','am','start','-S','-W','-n',activity)
        end=time.monotonic()+40
        while time.monotonic()<end:
            for candidate in adb('shell','pidof',a.package,check=False).decode().split():
                try:maps=root('cat',f'/proc/{candidate}/maps').decode()
                except subprocess.CalledProcessError:continue
                bases={int(line.split('-')[0],16) for line in maps.splitlines()
                       if line.split()[-1].endswith('/'+a.guest_library) and int(line.split()[2],16)==0}
                if len(bases)==1:
                    time.sleep(5)
                    return int(candidate),bases.pop()
            time.sleep(.2)
        raise RuntimeError('No unique loaded guest image')
    def inputs(base):
        ranges=[{'start':hex(base+s.va),'end':hex(base+s.va+s.memsz)} for s in image.segments if s.flags&1]
        note=image.sections['.note.gnu.build-id']
        proof=[{'address':hex(base),'bytes':image.data[:64].hex()},
               {'address':hex(base+note[3]),'bytes':image.span(note[4],note[5]).hex()}]
        return ranges,proof
    def scan(registry):
        end=time.monotonic()+45;counts=[]
        while time.monotonic()<end:
            state=registry.scan();counts.append(state)
            if state.get('complete'):return counts
            time.sleep(.01)
        raise RuntimeError('Initial scan exceeded deadline')
    try:
        pid,base=launch();ranges,proof=inputs(base)
        result.update(pid=pid,guestBase=hex(base))
        wrong=[dict(item) for item in proof];wrong[0]['bytes']='00'+wrong[0]['bytes'][2:]
        try:bad=LiveRegistry(a.device,pid,ranges,image_proof=wrong);bad.close();raise AssertionError('Wrong ELF was accepted')
        except Exception as error:
            assert 'Loaded guest image identity differs' in str(error),str(error)
            result['wrongImageRejected']=str(error)
        observer=LiveRegistry(a.device,pid,ranges,max_entries=131072,image_proof=proof)
        result['identity']=observer.identity;result['scan']=scan(observer)
        snapshot=observer.snapshot();result['initial']=snapshot
        assert not snapshot['broken'] and snapshot['activeTotal']>0,snapshot
        token=next(item for item in snapshot['active'] if item.get('valid'))
        result['oldToken']=token
        assert not observer.token('0'*32+':1')['valid']
        time.sleep(3);result['beforeExit']=observer.snapshot()
        adb('shell','am','force-stop',a.package)
        end=time.monotonic()+10
        while not observer.detached and time.monotonic()<end:time.sleep(.05)
        result['afterExit']=observer.token(token['id'])
        assert result['afterExit'].get('reason')=='process-detached',result['afterExit']
        result['events']=observer.events;result['closeExited']=observer.close()
        assert observer.token(token['id']).get('reason')=='observer-closed'
        observer=None
        next_pid,next_base=launch();next_ranges,next_proof=inputs(next_base)
        observer=LiveRegistry(a.device,next_pid,next_ranges,max_entries=131072,image_proof=next_proof)
        result['restartIdentity']=observer.identity;result['restartScan']=scan(observer)
        result['restartOldToken']=observer.token(token['id'])
        assert not result['restartOldToken']['valid']
        result['restart']=observer.snapshot();assert result['restart']['activeTotal']>0
        result['restartEvents']=observer.events;result['closeLive']=observer.close();observer=None
        command=[sys.executable,str(ROOT/'tools/jit_lifecycle.py'),'--device',a.device,'--pid',str(next_pid),
                 '--guest-base',hex(next_base),'--guest-elf',str(a.guest_elf),'--max-entries','131072',
                 '--seconds','15','--output',str(work/'cli')]
        cli=subprocess.run(command,capture_output=True,text=True,timeout=90)
        (work/'cli.log').write_text(cli.stdout+cli.stderr)
        result['cliExit']=cli.returncode
        result['cli']=json.loads((work/'cli/result.json').read_text())
        assert cli.returncode==0 and result['cli']['passed'],result['cli'].get('error')
        assert not json.loads((work/'cli/active.json').read_text())['valid']
        selected=next(item for item in result['restart']['active'] if item.get('valid'))
        offset=int(selected['guestPc'],16)-next_base
        narrow=[*command[:command.index('--max-entries')],'--range',hex(offset)+':4','--max-entries','4',
                '--seconds','1','--output',str(work/'range-cli')]
        narrow_run=subprocess.run(narrow,capture_output=True,text=True,timeout=90)
        (work/'range-cli.log').write_text(narrow_run.stdout+narrow_run.stderr)
        result['rangeCli']=json.loads((work/'range-cli/result.json').read_text())
        assert narrow_run.returncode==0 and result['rangeCli']['passed'],result['rangeCli'].get('error')
        assert all(int(item['guestPc'],16)==int(selected['guestPc'],16) for item in result['rangeCli']['final']['active'] if item.get('valid'))
        result['passed']=True
    except Exception as error:result['error']=str(error)
    finally:
        if observer:result['cleanup']=observer.close()
        adb('shell','am','force-stop',a.package,check=False)
        (work/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'passed':result['passed'],'package':a.package,'error':result.get('error')}))
    return 0 if result['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
