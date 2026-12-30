#!/usr/bin/env python3
"""Recheck saved JIT observation identities without attaching to or changing the target.

Success means these identities match at this check. It is not a lease on code-cache
residency and does not establish that a saved host PC is currently executing.
"""
import argparse,json,re,shlex,struct,subprocess,uuid
from pathlib import Path
from live_jit import address,mapped,process_start,elf_identity,BRIDGE_ID,TCB_ID,INTERPRETER_SITES


def check_record(event,read_memory,tcb_base):
    if event.get('resolution')==7:
        site=address(event['interpreterSite'])
        if INTERPRETER_SITES.get(site)!=(event.get('direction'),event.get('hostBytes')):
            raise ValueError('Unknown interpreter profile')
        for key,bytes_key in [('hostPc','hostBytes'),('guestPc','guestBytes')]:
            expected=bytes.fromhex(event[bytes_key])
            if read_memory(address(event[key]),len(expected))!=expected:
                raise ValueError('Interpreter observation instruction identity changed')
        return
    record=address(event['recordAddress'])
    entry=address(event['recordHostEntry'])
    identity=bytes.fromhex(event['recordBytes'])
    if len(identity)!=32 or read_memory(record,32)!=identity:
        raise ValueError('Translation record changed, was reused, or is unreadable')
    if struct.unpack_from('<QQ',identity,8)!=(address(event['recordGuestEntry']),entry):
        raise ValueError('Saved translation record is inconsistent')
    header=read_memory(entry,10)
    if header[:6]!=bytes.fromhex('c785300b0000') or tcb_base+struct.unpack_from('<I',header,6)[0]!=record:
        raise ValueError('Host entry no longer points to the saved translation record')
    for key,bytes_key in [('hostPc','hostBytes'),('guestPc','guestBytes')]:
        expected=bytes.fromhex(event[bytes_key])
        if not expected or read_memory(address(event[key]),len(expected))!=expected:
            raise ValueError(key+' instruction changed or became unreadable')
    for location,value in event.get('immutablePointers',[]):
        if read_memory(address(location),8)!=struct.pack('<Q',address(value)):
            raise ValueError('Immutable address source changed')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device',required=True)
    parser.add_argument('--capture',type=Path,required=True)
    parser.add_argument('--tracer',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.capture.stat().st_size>8*1024*1024: parser.error('Capture exceeds 8 MiB')
    saved=json.loads(args.capture.read_text())
    if saved.get('schema')!=2 or not saved.get('usable') or saved.get('device')!=args.device:
        parser.error('Expected a usable schema-2 capture from this device')
    pid,tid=saved['pid'],saved['tid']
    if not isinstance(pid,int) or not isinstance(tid,int) or min(pid,tid)<1: parser.error('Invalid process identity')
    remote='/data/local/tmp/houdini-check-'+uuid.uuid4().hex
    def adb(*parts,check=True):
        return subprocess.run(['adb','-s',args.device,*map(str,parts)],capture_output=True,timeout=30,check=check)
    def root(*parts): return adb('exec-out','su','-c',shlex.join(map(str,parts))).stdout
    def cat(path): return root('cat',path)
    report={'schema':1,'valid':False,'pid':pid,'tid':tid,'captureId':saved['captureId'],
            'scope':'Identity check at this check time; no attachment or residency guarantee'}
    try:
        if cat('/proc/sys/kernel/random/boot_id').decode().strip()!=saved['bootId']:
            raise ValueError('Device boot identity changed')
        if process_start(cat(f'/proc/{pid}/stat').decode())!=saved['processStart']:
            raise ValueError('Target process identity changed')
        if process_start(cat(f'/proc/{pid}/task/{tid}/stat').decode())!=saved['threadStart']:
            raise ValueError('Target thread identity changed')
        maps=cat(f'/proc/{pid}/maps').decode()
        tcb_base=None; bridge_base=None
        for name,expected in [('libhoudini.so',BRIDGE_ID),('libtcb.so',TCB_ID)]:
            paths={line.split(maxsplit=5)[5] for line in maps.splitlines()
                   if len(line.split(maxsplit=5))==6 and line.split(maxsplit=5)[5].endswith('/'+name)}
            if len(paths)!=1: raise ValueError('Translator image is absent or ambiguous')
            path=paths.pop()
            if elf_identity(cat(path))!=expected: raise ValueError('Translator build changed')
            bases={int(line.split('-',1)[0],16) for line in maps.splitlines()
                       if len(line.split(maxsplit=5))==6 and line.split(maxsplit=5)[5]==path and int(line.split()[2],16)==0}
            if len(bases)!=1: raise ValueError('Ambiguous translator image base')
            if name=='libtcb.so': tcb_base=bases.pop()
            else: bridge_base=bases.pop()
        root('mkdir',remote); adb('push',args.tracer,remote+'/htrace'); root('chmod','755',remote+'/htrace')
        def read_memory(location,size):
            if not 1<=size<=128: raise ValueError('Unexpected memory-check extent')
            mapped(maps,location,size,'r')
            root('rm','-f',remote+'/bytes')
            root(remote+'/htrace','dump',pid,hex(location),size,remote+'/bytes')
            data=cat(remote+'/bytes')
            if len(data)!=size: raise ValueError('Incomplete memory check')
            return data
        note=bytes.fromhex(saved['guestNoteBytes'])
        if read_memory(address(saved['guestNoteAddress']),len(note))!=note:
            raise ValueError('Loaded guest ELF identity changed')
        seen=set()
        for accepted in saved['accepted']:
            event=saved['events'][accepted['event']]
            if event.get('resolution')==7 and address(event['interpreterBase'])!=bridge_base:
                raise ValueError('Interpreter module base changed')
            key=(event['hostPc'],event['guestPc'],event['recordAddress'],event['recordBytes'],event['hostBytes'])
            if key in seen: continue
            mapped(maps,address(event['hostPc']),len(bytes.fromhex(event['hostBytes'])),'x')
            check_record(event,read_memory,tcb_base)
            seen.add(key)
        if process_start(cat(f'/proc/{pid}/stat').decode())!=saved['processStart']:
            raise ValueError('Process changed during identity checks')
        report.update(valid=True,uniquePairsChecked=len(seen))
    except (OSError,ValueError,KeyError,IndexError,subprocess.SubprocessError) as error:
        report['error']=str(error)
    finally:
        for command in [('rm','-f',remote+'/bytes',remote+'/htrace'),('rmdir',remote)]:
            adb('exec-out','su','-c',shlex.join(command),check=False)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x') as output: output.write(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))
    return 0 if report['valid'] else 1


if __name__=='__main__': raise SystemExit(main())
