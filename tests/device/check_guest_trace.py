#!/usr/bin/env python3
"""Build, trace and remove an owned ARM64 fixture; require every named instruction."""
import argparse,collections,json,shlex,subprocess,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device',required=True)
    parser.add_argument('--tracer',type=Path,required=True)
    parser.add_argument('--mode',choices=['warm','cold','cold-integer','cold-integer-offset'],default='warm')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    work=args.output.resolve(); work.mkdir(parents=True,exist_ok=False)
    def adb(*parts,check=True):
        result=subprocess.run(['adb','-s',args.device,*map(str,parts)],capture_output=True,text=True,timeout=30)
        if check and result.returncode: raise RuntimeError(result.stdout+result.stderr)
        return result.stdout.strip()
    def root(*parts): return adb('shell','su','-c',shlex.quote(shlex.join(map(str,parts))))
    cold=args.mode.startswith('cold')
    integer=args.mode.startswith('cold-integer')
    source=ROOT/'tests/device'/({'cold':'guest_cold_trace_probe.cpp','cold-integer':'guest_integer_trace_probe.cpp',
                              'cold-integer-offset':'guest_integer_offset_probe.cpp','warm':'guest_trace_probe.cpp'}[args.mode])
    receipt={'mode':args.mode,'passed':False}; package=None; process=None
    try:
        subprocess.run([sys.executable,str(ROOT/'tests/device/run_guest_probe.py'),'--device',args.device,
            '--source',str(source),'--keep-installed','--extract-libraries','--output',str(work/'fixture.json')],
            stdout=subprocess.DEVNULL,check=True,timeout=120)
        fixture=json.loads((work/'fixture.json').read_text()); package=fixture['package']; point=fixture['result']
        if not package.startswith('org.template.guestprobe.run'): raise ValueError('Unexpected fixture package')
        receipt['fixture']=fixture
        command=[sys.executable,str(ROOT/'tools/live_jit.py'),'--device',args.device,'--pid',str(point['pid']),
            '--tid',str(point['tid']),'--address',point['counter'],'--guest-base',point['guestBase'],
            '--guest-elf',str(work/'fixture.so'),'--tracer',str(args.tracer.resolve()),
            '--hits','4' if args.mode=='cold' else '16','--seconds','15','--output',str(work/'capture')]
        with (work/'driver.log').open('w') as log:
            process=subprocess.Popen(command,stdout=log,stderr=subprocess.STDOUT)
            if cold:
                deadline=time.monotonic()+20
                while time.monotonic()<deadline and process.poll() is None:
                    status=root('cat',f'/proc/{point["pid"]}/task/{point["tid"]}/status')
                    tracer=next(line.split()[1] for line in status.splitlines() if line.startswith('TracerPid:'))
                    if tracer!='0':
                        root('touch',f'/data/user/0/{package}/files/jit-cold.go')
                        break
                    time.sleep(.05)
            process.wait(timeout=60)
        capture=json.loads((work/'capture/capture.json').read_text())
        keys=([f'guest{kind}{width}' for width in (8,16,32,64) for kind in ('Load','Store')]
              if integer else ['guestLoad','guestStore']+([] if cold else ['adjacentLoad','adjacentStore']))
        base=int(point['guestBase'],16)
        expected={int(point[key],16)-base for key in keys}
        observed={int(event['guestElfPc'],16) for event in capture['accepted']}
        if process.returncode or not capture.get('cleanupConfirmed') or observed!=expected:
            raise RuntimeError('Not every independently named instruction was verified with clean detach')
        if cold:
            # A missed first access cannot pass using later accesses or the final
            # result-file read: require all four named cold load/store events.
            if len(capture['accepted'])!=len(keys)*2 or any(pair['kind']!='interpreter-context' for pair in capture['accepted']):
                raise RuntimeError('Cold fixture did not retain every expected interpreter event')
            counts=collections.Counter(int(pair['guestElfPc'],16) for pair in capture['accepted'])
            if counts!={pc:2 for pc in expected}: raise RuntimeError('Missing or duplicated cold instruction event')
            if root('cat',f'/data/user/0/{package}/files/jit-cold.done')!=('15' if integer else '9'):
                raise RuntimeError('Cold fixture behavior was altered')
        receipt.update(passed=True,accepted=len(capture['accepted']),rejected=len(capture['rejected']),
                       uniqueInstructions=len(observed),cleanupConfirmed=True)
    except Exception as error:
        receipt['error']=str(error)
    finally:
        if package:
            receipt['stop']=adb('shell','am','force-stop',package,check=False)
            if process and process.poll() is None:
                try: process.wait(timeout=20)
                except subprocess.TimeoutExpired: process.terminate(); process.wait(timeout=10)
            receipt['uninstall']=adb('uninstall',package,check=False)
        (work/'result.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({k:v for k,v in receipt.items() if k!='fixture'},indent=2))
    return 0 if receipt['passed'] else 1

if __name__=='__main__': raise SystemExit(main())
