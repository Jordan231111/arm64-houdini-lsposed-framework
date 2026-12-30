#!/usr/bin/env python3
"""Owned code-change/retirement/republication test for the external lifecycle observer."""
import argparse,json,shlex,subprocess,sys,time,uuid
from pathlib import Path
import frida
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'))
from elf_utils import ElfImage
def main():
    if not __debug__:raise SystemExit('Acceptance requires assertions')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--device',required=True);p.add_argument('--tracer',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--cycles',type=int,default=3)
    a=p.parse_args()
    if not 1<=a.cycles<=50:p.error('Require 1..50 cycles')
    work=a.output.resolve();work.mkdir(parents=True,exist_ok=False)
    receipt={'passed':False,'cycles':[]};package=None;session=None;script=None;port=None;messages=[]
    def adb(*parts,check=True):return subprocess.run(['adb','-s',a.device,*map(str,parts)],capture_output=True,timeout=30,check=check).stdout
    def root(*parts):return adb('exec-out','su','-c',shlex.join(map(str,parts)))
    def run(script,*args):subprocess.run([sys.executable,str(ROOT/script),*map(str,args)],check=True,capture_output=True,timeout=150)
    try:
        run('tests/device/run_guest_probe.py','--device',a.device,'--source',ROOT/'tests/device/guest_mapping_lifecycle_probe.cpp',
            '--extra-source',ROOT/'app/src/main/cpp/guest_hook.cpp','--extra-source',ROOT/'app/src/main/cpp/native_utils.cpp',
            '--keep-installed','--extract-libraries','--output',work/'fixture.json')
        fixture=json.loads((work/'fixture.json').read_text());point=fixture['result'];package=fixture['package'];receipt['fixture']=fixture
        run('tools/live_jit.py','--device',a.device,'--pid',point['pid'],'--tid',point['tid'],
            '--address',point['counter'],'--guest-base',point['guestBase'],'--guest-elf',work/'fixture.so',
            '--tracer',a.tracer.resolve(),'--hits',8,'--seconds',10,'--output',work/'capture')
        capture=json.loads((work/'capture/capture.json').read_text())
        seeds={e['recordAddress']:e for e in capture['events'] if e.get('verified') and e['resolution']==3}
        image=ElfImage(work/'fixture.so');base=int(point['guestBase'],16)
        ranges=[{'start':hex(base+s.va),'end':hex(base+s.va+s.memsz)} for s in image.segments if s.flags&1]
        profile=json.loads((ROOT/'tools/profiles/houdini-9534e5d5-cache.json').read_text())
        port=adb('forward','tcp:0','tcp:27042').decode().strip()
        session=frida.get_device_manager().add_remote_device('127.0.0.1:'+port).attach(point['pid'])
        script=session.create_script((ROOT/'tools/jit_lifecycle_agent.js').read_text())
        script.on('message',lambda message,data:messages.append(message));script.load()
        note=image.sections['.note.gnu.build-id']
        proofs=[{'address':hex(base),'bytes':image.data[:64].hex()},
                {'address':hex(base+note[3]),'bytes':image.span(note[4],note[5]).hex()}]
        config={'observerId':uuid.uuid4().hex,'profile':profile,'ranges':ranges,'seeds':list(seeds.values()),'imageProof':proofs}
        for name,bad,expected in [
            ('wrongTranslator',dict(config,profile=dict(profile,houdiniBuildId='0'*40)),'Unreviewed translator build'),
            ('wrongHookBytes',dict(config,profile=dict(profile,hooks=[dict(site,bytes='00'*16) for site in profile['hooks']])),'Cache hook bytes differ'),
            ('wrongGuestImage',dict(config,imageProof=[{'address':hex(base),'bytes':'00'*64}]),'Loaded guest image identity differs')]:
            try:script.exports_sync.start(bad);raise AssertionError(name+' unexpectedly accepted')
            except Exception as error:
                assert expected in str(error),str(error)
                receipt[name+'Rejected']=str(error)
        receipt['started']=script.exports_sync.start(config)
        end=time.monotonic()+10;scan={}
        while time.monotonic()<end:
            scan=script.exports_sync.scan()
            if scan.get('complete'):break
            time.sleep(.02)
        assert scan.get('complete'),scan
        receipt['initialScan']=scan
        def command(value):
            root('sh','-c','printf %s '+shlex.quote(value)+' > '+shlex.quote(f'/data/user/0/{package}/files/mapping.command'))
            limit=time.monotonic()+5
            while time.monotonic()<limit:
                try:state=json.loads(root('cat',f'/data/user/0/{package}/files/mapping.state'))
                except ValueError:state={}
                if state.get('command')==value:
                    assert not state.get('error'),state;return state
                time.sleep(.05)
            raise RuntimeError('Command did not complete: '+value)
        def entry():
            limit=time.monotonic()+(0.5 if 'unmappedAccess' in receipt else 5)
            while time.monotonic()<limit:
                value=script.exports_sync.lookup(point['guestLoad'],0)
                if value.get('valid'):return value
                time.sleep(.05)
            fallback=work/'unmapped-access'
            if not fallback.exists():
                run('tools/live_jit.py','--device',a.device,'--pid',point['pid'],'--tid',point['tid'],
                    '--address',point['counter'],'--guest-base',point['guestBase'],'--guest-elf',work/'fixture.so',
                    '--tracer',a.tracer.resolve(),'--hits',12,'--seconds',10,'--output',fallback)
                observed=json.loads((fallback/'capture.json').read_text())
                receipt['unmappedAccess']={'usable':observed['usable'],'events':observed['events']}
                wanted={int(point['guestLoad'],16),int(point['guestStore'],16)}
                events=observed['events']
                assert observed['usable'] and observed['cleanupConfirmed'] and len(events)==12
                assert all(e['verified'] and e['resolution']==7 and not e['inJit'] and int(e['guestPc'],16) in wanted for e in events)
                assert {int(e['guestPc'],16) for e in events}==wanted
            assert value.get('reason')=='not-present-in-cache-map',value
            return {**value,'independentlyObservedInterpreter':True}
        old=[]
        for cycle in range(a.cycles):
            current=entry()
            if current['valid']:old.append(current['id'])
            command('pause:'+str(cycle))
            command('patch:'+str(cycle))
            retired=script.exports_sync.token(current['id']) if current['valid'] else current
            assert not retired['valid'],retired
            patched=command('run:'+str(cycle));time.sleep(.2)
            patched_mapping=script.exports_sync.lookup(point['guestLoad'],0)
            command('pause:restore'+str(cycle));command('restore:'+str(cycle));restored=command('run:restore'+str(cycle))
            fresh=entry()
            if fresh['valid'] and current['valid']:assert fresh['id']!=current['id']
            assert all(not script.exports_sync.token(token)['valid'] for token in old)
            receipt['cycles'].append({'old':current,'retired':retired,'patchedBehavior':patched,
                                      'patchedMapping':patched_mapping,'restoredBehavior':restored,'fresh':fresh})
        command('pause:finish');receipt['snapshot']=script.exports_sync.snapshot()
        assert not receipt['snapshot']['broken']
        receipt['stopObserver']=script.exports_sync.stop();command('finish:1')
        assert all(not script.exports_sync.token(token)['valid'] for token in old)
        assert any(item.get('payload',{}).get('kind')=='block-released' for item in messages),'No physical translation-block release witnessed'
        receipt['mappedCycles']=sum(item['old']['valid'] for item in receipt['cycles'])
        receipt['interpreterCycles']=sum(not item['fresh']['valid'] for item in receipt['cycles'])
        assert receipt['mappedCycles']>0
        receipt['passed']=True
    except Exception as error:
        receipt['error']=str(error)
        if package:
            receipt['failureState']=root('cat',f'/data/user/0/{package}/files/mapping.state').decode(errors='replace')
    finally:
        if script:
            try:script.exports_sync.stop();script.unload()
            except Exception as error:receipt['agentCleanupError']=str(error)
        if session:session.detach()
        if port:adb('forward','--remove','tcp:'+port)
        if package:adb('shell','am','force-stop',package,check=False);receipt['uninstall']=adb('uninstall',package,check=False).decode()
        receipt['events']=messages;(work/'result.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({'passed':receipt['passed'],'cycles':len(receipt['cycles']),'events':len(messages),'error':receipt.get('error')}))
    return 0 if receipt['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
