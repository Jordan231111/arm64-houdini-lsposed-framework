#!/usr/bin/env python3
"""Stress bounded watchpoint cleanup on a continuously executing owned guest."""
import argparse,json,re,shlex,subprocess,sys,time,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
def main():
    if not __debug__:raise SystemExit('Acceptance requires Python assertions')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--device',required=True);p.add_argument('--tracer',required=True,type=Path)
    p.add_argument('--output',required=True,type=Path)
    a=p.parse_args();work=a.output.resolve();work.mkdir(parents=True,exist_ok=False)
    remote='/data/local/tmp/trace-cleanup-'+uuid.uuid4().hex
    report={'passed':False,'cases':[]};package=None;active=None
    def adb(*parts,check=True):
        return subprocess.run(['adb','-s',a.device,*map(str,parts)],capture_output=True,timeout=30,check=check)
    def root(*parts,check=True):return adb('shell','su','-c',shlex.quote(shlex.join(map(str,parts))),check=check)
    def read(path):return adb('exec-out','su','-c',shlex.join(['cat',path])).stdout
    def stamp(pid,tid):
        raw=read(f'/proc/{pid}/task/{tid}/stat').decode();return raw[raw.rfind(')')+2:].split()[19]
    try:
        subprocess.run([sys.executable,str(ROOT/'tests/device/run_guest_probe.py'),'--device',a.device,
            '--source',str(ROOT/'tests/device/guest_trace_probe.cpp'),'--keep-installed','--extract-libraries',
            '--output',str(work/'fixture.json')],check=True,capture_output=True,timeout=120)
        fixture=json.loads((work/'fixture.json').read_text());point=fixture['result'];package=fixture['package']
        assert re.fullmatch(r'org\.template\.guestprobe\.run[0-9a-f]{12}',package)
        report['fixture']=fixture;pid,tid=point['pid'],point['tid'];start=stamp(pid,tid)
        root('mkdir',remote);adb('push',a.tracer.resolve(),remote+'/htrace');root('chmod','755',remote+'/htrace')
        info=json.loads(root(remote+'/htrace','--integration-info').stdout);assert info['cleanupVersion']==2
        def counter():
            root('rm','-f',remote+'/counter')
            root(remote+'/htrace','dump',pid,point['counter'],8,remote+'/counter')
            data=read(remote+'/counter');assert len(data)==8
            return int.from_bytes(data,'little')
        cases=[('limit-'+str(n),n,5,False) for n in (1,2,3,4,15,16,17,31)]
        cases += [('deadline-'+str(n),0,1,False) for n in range(4)]
        cases += [('cancel-'+str(n),0,15,True) for n in range(4)]
        for name,hits,seconds,cancel in cases:
            before=counter()
            command=shlex.join([remote+'/htrace','wtrace',str(pid),point['counter'],'8',str(hits),
                               '--tid',str(tid),'--seconds',str(seconds),'--reads','--quiet'])
            with (work/(name+'.log')).open('wb') as log:
                active=subprocess.Popen(['adb','-s',a.device,'shell','su','-c',shlex.quote(command)],
                                        stdout=subprocess.DEVNULL,stderr=log)
                if cancel:
                    deadline=time.monotonic()+5
                    while time.monotonic()<deadline:
                        status=read(f'/proc/{pid}/task/{tid}/status').decode()
                        tracer=int(re.search(r'^TracerPid:\s+(\d+)',status,re.M)[1])
                        if tracer:
                            assert read(f'/proc/{tracer}/cmdline').split(b'\0')[0].decode()==remote+'/htrace'
                            time.sleep(.1);root('kill','-TERM',tracer);break
                        time.sleep(.02)
                    else:raise RuntimeError('Cancellation case never attached')
                code=active.wait(timeout=25);active=None
            text=(work/(name+'.log')).read_text(errors='replace')
            assert code==0 and f'[cleanup] tid={tid} debug_restored=1 detached=1 waited_stop=1 pending_hw=0' in text,text[-1500:]
            expected='signal received' if cancel else 'deadline reached' if hits==0 else 'hit limit reached'
            assert '[wtrace] '+expected in text,'The requested termination path was not exercised'
            time.sleep(.15)
            status=read(f'/proc/{pid}/task/{tid}/status').decode()
            assert re.search(r'^TracerPid:\s+0$',status,re.M) and not re.search(r'^State:\s+[tT]',status,re.M)
            assert stamp(pid,tid)==start and counter()>before,'Target did not retain identity and forward progress'
            report['cases'].append({'name':name,'passed':True,'counterAdvanced':True})
            print(name+' passed',flush=True)
        time.sleep(2)
        assert stamp(pid,tid)==start
        report['passed']=True
    except Exception as error:report['error']=str(error)
    finally:
        if active:
            try:active.wait(timeout=20)
            except subprocess.TimeoutExpired:active.terminate()
        if package:
            report['stop']=adb('shell','am','force-stop',package,check=False).stdout.decode()
            report['uninstall']=adb('uninstall',package,check=False).stdout.decode()
        root('rm','-f',remote+'/htrace',remote+'/counter',check=False);root('rmdir',remote,check=False)
        (work/'result.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'passed':report['passed'],'cases':len(report['cases']),'error':report.get('error')}))
    return 0 if report['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
