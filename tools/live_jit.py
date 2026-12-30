#!/usr/bin/env python3
"""Capture bounded, observed host/guest instruction pairs using an external htrace build.

This is a diagnostic tool, never a runtime dependency. Records describe past
observations in one process; they are not reusable translation-cache pointers.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex
import struct
import subprocess
import time
import uuid

from elf_utils import ElfImage
from guest_pc import address, build_id

BRIDGE_ID = '9534e5d5bc1633fd1d9ebfcb40d3a1acec53a177'


def elf_identity(data):
    """Read bounded ELF64 PT_NOTE records, independently of machine architecture."""
    if data[:7] != b'\x7fELF\x02\x01\x01' or len(data) < 64:
        raise ValueError('Expected ELF64 little-endian image')
    phoff = struct.unpack_from('<Q', data, 32)[0]
    size, count = struct.unpack_from('<HH', data, 54)
    if size < 56 or count > 4096 or phoff + size*count > len(data):
        raise ValueError('Invalid program headers')
    for i in range(count):
        kind, _, off, _, _, length, _, _ = struct.unpack_from('<IIQQQQQQ', data, phoff+i*size)
        if kind != 4 or length > 1024*1024 or off+length > len(data):
            continue
        end = off+length
        while off+12 <= end:
            namesz, descsz, typ = struct.unpack_from('<III', data, off)
            off += 12
            desc = off+((namesz+3)&~3)
            next_note = desc+((descsz+3)&~3)
            if next_note > end:
                break
            if typ == 3 and namesz == 4 and data[off:off+4] == b'GNU\0' and 1 <= descsz <= 64:
                return data[desc:desc+descsz].hex()
            off = next_note
    raise ValueError('Missing GNU build identity')


def process_start(stat):
    if ')' not in stat:
        raise ValueError('Process/thread identity is unavailable')
    fields = stat[stat.rfind(')')+2:].split()
    if len(fields)<20 or not fields[19].isdigit():
        raise ValueError('Process/thread start identity is malformed')
    return int(fields[19])


def mapped(maps, pc, size, permission):
    for line in maps.splitlines():
        parts = line.split(maxsplit=5)
        lo, hi = (int(v,16) for v in parts[0].split('-'))
        if lo <= pc and pc+size <= hi and permission in parts[1]:
            return line
    raise ValueError('Observed instruction is outside the required live mapping')


def validated_pair(event, image, base):
    if event.get('schema') != 1 or event.get('verified') is not True or event.get('resolution') != 3:
        raise ValueError('Provider did not establish an ordered JIT memory-access pair')
    host, guest = address(event['hostPc']), address(event['guestPc'])
    host_bytes, guest_bytes = bytes.fromhex(event['hostBytes']), bytes.fromhex(event['guestBytes'])
    if not 1 <= len(host_bytes) <= 15 or len(guest_bytes) != 4 or guest < base or guest%4:
        raise ValueError('Invalid instruction extent')
    relative = guest-base
    segment = image.segment_at(relative,4,executable=True)
    if not segment or image.span(segment.offset+relative-segment.va,4) != guest_bytes:
        raise ValueError('Guest instruction differs from the identified ELF')
    if address(event['resumePc']) != host+len(host_bytes):
        raise ValueError('Host trap PC does not follow the recorded instruction')
    return host, relative


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--device',required=True)
    p.add_argument('--pid',required=True,type=int)
    p.add_argument('--tid',required=True,type=int)
    p.add_argument('--address',required=True,type=address)
    p.add_argument('--length',type=int,default=8)
    p.add_argument('--hits',type=int,default=8)
    p.add_argument('--seconds',type=int,default=10)
    p.add_argument('--guest-base',required=True,type=address)
    p.add_argument('--guest-elf',required=True,type=Path)
    p.add_argument('--tracer',required=True,type=Path,help='External patched x86_64 htrace binary')
    p.add_argument('--output',required=True,type=Path)
    a=p.parse_args()
    if min(a.pid,a.tid)<1 or not 1<=a.length<=32 or not 1<=a.hits<=1000 or not 1<=a.seconds<=60:
        p.error('Require positive IDs, 1..32 bytes, 1..1000 hits and 1..60 seconds')
    if a.address+a.length >= 2**64:
        p.error('Watch range overflow')
    if (a.address&7)+a.length>32:
        p.error('The aligned watch range must fit four hardware slots without rotation')
    work=a.output.resolve()
    work.mkdir(parents=True,exist_ok=False)
    remote='/data/local/tmp/houdini-capture-'+uuid.uuid4().hex
    def adb(*args,timeout=30,check=True):
        return subprocess.run(['adb','-s',a.device,*map(str,args)],capture_output=True,timeout=timeout,check=check)
    def root(*args,timeout=30):
        return adb('exec-out','su','-c',shlex.join(map(str,args)),timeout=timeout).stdout
    def cat(path):
        return root('cat',path)
    record={'schema':1,'kind':'observed-jit-pairs','usable':False,'pid':a.pid,'tid':a.tid,
            'device':a.device,'captureId':uuid.uuid4().hex,'startedUnixNs':time.time_ns(),
            'scope':'One selected thread and watched byte range; historical observations only',
            'events':[],'accepted':[],'rejected':[]}
    try:
        image=ElfImage(a.guest_elf)
        record.update(buildId=build_id(image),guestBase=hex(a.guest_base),
                      guestSha256=hashlib.sha256(image.data).hexdigest(),
                      tracerSha256=hashlib.sha256(a.tracer.read_bytes()).hexdigest())
        record['bootId']=cat('/proc/sys/kernel/random/boot_id').decode().strip()
        record['processStart']=process_start(cat(f'/proc/{a.pid}/stat').decode())
        record['threadStart']=process_start(cat(f'/proc/{a.pid}/task/{a.tid}/stat').decode())
        before=cat(f'/proc/{a.pid}/maps').decode()
        (work/'maps-before.txt').write_text(before)
        bridge_paths={line.split(maxsplit=5)[5] for line in before.splitlines()
                      if len(line.split(maxsplit=5))==6 and line.split(maxsplit=5)[5].endswith('/libhoudini.so')}
        if len(bridge_paths)!=1:
            raise ValueError('Expected one live Houdini image')
        bridge=cat(bridge_paths.pop())
        record['bridgeBuildId']=elf_identity(bridge)
        record['bridgeSha256']=hashlib.sha256(bridge).hexdigest()
        if record['bridgeBuildId']!=BRIDGE_ID:
            raise ValueError('Unvalidated bridge build; no tracer attached')
        root('mkdir',remote)
        adb('push',a.tracer,remote+'/htrace')
        root('chmod','755',remote+'/htrace')
        def read_memory(pc,size):
            root('rm','-f',remote+'/memory')
            root(remote+'/htrace','dump',a.pid,hex(pc),size,remote+'/memory')
            data=cat(remote+'/memory')
            if len(data)!=size:
                raise ValueError('Incomplete live memory read')
            return data
        if read_memory(a.guest_base,64)!=image.data[:64]:
            raise ValueError('Guest load bias does not identify the supplied ELF')
        note=image.sections['.note.gnu.build-id']
        if read_memory(a.guest_base+note[3],note[5])!=image.span(note[4],note[5]):
            raise ValueError('Live guest build identity differs')
        mapped(before,a.address,a.length,'r')
        command=[remote+'/htrace','wtrace',str(a.pid),hex(a.address),str(a.length),str(a.hits),
                 '--tid',str(a.tid),'--seconds',str(a.seconds),'--reads','--quiet']
        result=adb('exec-out','su','-c',shlex.join(command),timeout=a.seconds+30,check=False)
        raw=(result.stdout+result.stderr).decode(errors='replace')
        (work/'trace.log').write_text(raw)
        record['tracerExitCode']=result.returncode
        cleanup=f'[cleanup] tid={a.tid} debug_restored=1 detached=1'
        if result.returncode or cleanup not in raw:
            raise ValueError('Tracer did not confirm debug-register restoration and detach')
        record['cleanupConfirmed']=True
        if process_start(cat(f'/proc/{a.pid}/stat').decode())!=record['processStart']:
            raise ValueError('Process changed during capture')
        if process_start(cat(f'/proc/{a.pid}/task/{a.tid}/stat').decode())!=record['threadStart']:
            raise ValueError('Thread changed during capture')
        status=cat(f'/proc/{a.pid}/task/{a.tid}/status').decode()
        (work/'thread-after.txt').write_text(status)
        if not re.search(r'^TracerPid:\s+0$',status,re.M) or re.search(r'^State:\s+[tT]',status,re.M):
            raise ValueError('Thread is still traced or stopped')
        after=cat(f'/proc/{a.pid}/maps').decode()
        (work/'maps-after.txt').write_text(after)
        for line in raw.splitlines():
            if not line.startswith('HTRACE_JSON '):
                continue
            event=json.loads(line[len('HTRACE_JSON '):])
            record['events'].append(event)
            try:
                if event['pid']!=a.pid or event['tid']!=a.tid:
                    raise ValueError('Event identity mismatch')
                host,relative=validated_pair(event,image,a.guest_base)
                for maps in [before,after]:
                    mapped(maps,host,len(bytes.fromhex(event['hostBytes'])),'x')
                    mapped(maps,a.guest_base+relative,4,'r')
                for pc,expected in [(host,event['hostBytes']),(a.guest_base+relative,event['guestBytes'])]:
                    if read_memory(pc,len(bytes.fromhex(expected))).hex()!=expected:
                        raise ValueError('Observed instruction changed before post-capture verification')
                record['accepted'].append({'hostPc':hex(host),'guestElfPc':hex(relative),'event':len(record['events'])-1})
            except (ValueError,KeyError) as error:
                record['rejected'].append({'event':len(record['events'])-1,'reason':str(error)})
        by_host={}
        for pair in record['accepted']:
            by_host.setdefault(pair['hostPc'],set()).add(pair['guestElfPc'])
        if any(len(values)>1 for values in by_host.values()):
            raise ValueError('Ambiguous host address within this capture')
        record['usable']=bool(record['accepted'])
        if record['usable']:
            # Compatible offline symbolization input. It carries no live-pointer guarantee.
            (work/'pairs.json').write_text(json.dumps({'buildId':record['buildId'],
                'pairs':[[host,next(iter(values))] for host,values in by_host.items()]},indent=2)+'\n')
    except (OSError,ValueError,KeyError,subprocess.SubprocessError) as error:
        record['error']=str(error)
    finally:
        record['endedUnixNs']=time.time_ns()
        (work/'capture.json').write_text(json.dumps(record,indent=2)+'\n')
        # Fixed files beneath this invocation's unique diagnostic directory only.
        for command in [('rm','-f',remote+'/memory',remote+'/htrace'),('rmdir',remote)]:
            adb('exec-out','su','-c',shlex.join(command),check=False)
    print(json.dumps({key:record[key] for key in ['usable','pid','tid']}
                     | {'accepted':len(record['accepted']),'error':record.get('error')},indent=2))
    return 0 if record['usable'] else 1


if __name__=='__main__':
    raise SystemExit(main())
