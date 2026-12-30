#!/usr/bin/env python3
"""Owned live checkpoint, refusal and watchdog tests under ARM64 translation."""
import argparse,json,re,shlex,subprocess,sys,time,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
def main():
    if not __debug__: raise SystemExit('Device acceptance requires Python assertions')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--device',required=True)
    p.add_argument('--tracer',required=True,type=Path)
    p.add_argument('--helper',required=True,type=Path)
    p.add_argument('--watchdog-helper',required=True,type=Path,help='Build with --test-hold-ms 2500')
    p.add_argument('--output',required=True,type=Path)
    a=p.parse_args(); work=a.output.resolve();work.mkdir(parents=True,exist_ok=False)
    remote='/data/local/tmp/snapshot-test-'+uuid.uuid4().hex
    receipt={'passed':False,'checks':[]}; package=None; suspended=None
    def adb(*parts,check=True):
        return subprocess.run(['adb','-s',a.device,*map(str,parts)],capture_output=True,timeout=30,check=check)
    def root(*parts,check=True):
        return adb('shell','su','-c',shlex.quote(shlex.join(map(str,parts))),check=check)
    def run_script(script,*parts,check=True):
        return subprocess.run([sys.executable,str(ROOT/script),*map(str,parts)],capture_output=True,
                              text=True,timeout=120,check=check)
    def state(pid):
        raw=root('cat',f'/proc/{pid}/status').stdout.decode()
        return next(line.split()[1] for line in raw.splitlines() if line.startswith('State:'))
    def compare(capture,name,valid):
        output=work/(name+'.json')
        result=run_script('tools/check_jit_capture.py','--device',a.device,'--capture',capture,
            '--snapshot-helper',a.helper.resolve(),'--output',output,check=False)
        value=json.loads(output.read_text()); assert value['valid']==valid,value
        assert (result.returncode==0)==valid,value
        receipt['checks'].append({'name':name,**value}); return value
    try:
        run_script('tests/device/run_guest_probe.py','--device',a.device,'--source',ROOT/'tests/device/guest_trace_probe.cpp',
                   '--keep-installed','--extract-libraries','--output',work/'fixture.json')
        fixture=json.loads((work/'fixture.json').read_text());package=fixture['package'];point=fixture['result']
        assert re.fullmatch(r'org\.template\.guestprobe\.run[0-9a-f]{12}',package)
        receipt['fixture']=fixture; pid=point['pid']
        result=run_script('tools/live_jit.py','--device',a.device,'--pid',pid,'--tid',point['tid'],
            '--address',point['counter'],'--guest-base',point['guestBase'],'--guest-elf',work/'fixture.so',
            '--tracer',a.tracer.resolve(),'--hits','16','--seconds','15','--output',work/'capture')
        (work/'trace-driver.log').write_text(result.stdout+result.stderr)
        capture=work/'capture/capture.json';saved=json.loads(capture.read_text())
        first=compare(capture,'valid',True)
        assert first['checkpoint']['quiescent'] and first['checkpoint']['resumed']
        for i in range(2): compare(capture,'repeat-'+str(i),True)
        changed=json.loads(capture.read_text())
        record=changed['events'][changed['accepted'][0]['event']]['recordAddress']
        for event in changed['events']:
            if event['recordAddress']==record:
                value=bytearray.fromhex(event['recordBytes']);value[0]^=1;event['recordBytes']=value.hex()
        wrong=work/'mismatched-capture.json';wrong.write_text(json.dumps(changed))
        mismatch=compare(wrong,'mismatched',False)
        assert mismatch['checkpoint']['resumed'] and state(pid) not in ('T','t')
        root('mkdir',remote)
        for path,name in [(a.helper,'normal'),(a.watchdog_helper,'held'),(a.tracer,'htrace'),(work/'valid.manifest.txt','manifest')]:
            adb('push',path.resolve(),remote+'/'+name)
        root('chmod','755',remote+'/normal',remote+'/held',remote+'/htrace')
        invalid=[f'T {point["tid"]} {saved["threadStart"]}\nB ffffffffffffffff 00\n',
                 f'T {point["tid"]} {saved["threadStart"]}\nB 1000 '+('ff'*129)+'\n',
                 'B 1000 ff\n',f'T {point["tid"]} {saved["threadStart"]}\nB 1000 zz\n']
        for index,text in enumerate(invalid):
            path=work/f'invalid-{index}.manifest';path.write_text(text)
            adb('push',path,remote+'/invalid')
            result=root(remote+'/normal',pid,saved['processStart'],remote+'/invalid',check=False)
            value=json.loads(result.stdout)
            assert not value['valid'] and not value['quiescent'] and not value['resumed'],value
            assert state(pid) not in ('T','t')
            receipt['checks'].append({'name':'invalid-manifest-'+str(index),**value})
        def counter():
            root(remote+'/htrace','dump',pid,point['counter'],8,remote+'/counter')
            return int.from_bytes(adb('exec-out','su','-c',shlex.join(['cat',remote+'/counter'])).stdout,'little')
        def held():
            command=shlex.join([remote+'/held',str(pid),str(saved['processStart']),remote+'/manifest'])
            process=subprocess.Popen(['adb','-s',a.device,'shell','su','-c',shlex.quote(command)],
                                     stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            # The native helper has a two-second watchdog and no unbounded wait.
            line=process.stderr.readline(); match=re.search(r'SNAPSHOT_STOPPED helper=(\d+) watchdog=(\d+)',line)
            assert match,(line,process.communicate(timeout=10))
            return process,int(match[1]),line
        before=counter()
        suspended,_,line=held()
        assert state(pid)=='T'
        refused=root(remote+'/normal',pid,saved['processStart'],remote+'/manifest',check=False)
        value=json.loads(refused.stdout);assert not value['valid'] and not value['resumed'],value
        assert state(pid)=='T','Refusal resumed a stop owned by another inspector'
        receipt['checks'].append({'name':'existing-stop-preserved',**value})
        out,err=suspended.communicate(timeout=10);suspended=None
        (work/'watchdog-timeout.log').write_text(line+err+out)
        value=json.loads(out);assert not value['valid'] and value['resumed'],value
        assert state(pid) not in ('T','t') and counter()>before
        receipt['checks'].append({'name':'watchdog-ceiling-resumed',**value})
        before=counter()
        suspended,helper_pid,line=held()
        commandline=root('cat',f'/proc/{helper_pid}/cmdline').stdout.split(b'\0')[0].decode()
        assert commandline==remote+'/held','Unexpected fault-injection target'
        root('kill','-9',helper_pid)
        out,err=suspended.communicate(timeout=10);suspended=None
        (work/'watchdog-parent-killed.log').write_text(line+err+out)
        assert state(pid) not in ('T','t') and counter()>before
        receipt['checks'].append({'name':'watchdog-parent-death-resumed','passed':True})
        compare(capture,'after-watchdogs',True)
        adb('shell','am','force-stop',package)
        compare(capture,'after-exit',False)
        receipt['passed']=True
    except Exception as error: receipt['error']=str(error)
    finally:
        if suspended:
            try:suspended.communicate(timeout=10)
            except subprocess.TimeoutExpired:suspended.terminate()
        if package:
            receipt['stop']=adb('shell','am','force-stop',package,check=False).stdout.decode()
            receipt['uninstall']=adb('uninstall',package,check=False).stdout.decode()
        root('rm','-f',*[remote+'/'+name for name in ('normal','held','htrace','manifest','counter','invalid')],check=False)
        root('rmdir',remote,check=False)
        (work/'result.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({'passed':receipt['passed'],'checks':len(receipt['checks']),'error':receipt.get('error')}))
    return 0 if receipt['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
