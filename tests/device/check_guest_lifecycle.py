#!/usr/bin/env python3
"""Run a prepared Unity unload/resume fixture through Vector and preserve all phases."""
import argparse,hashlib,json,re,shlex,subprocess,time
from pathlib import Path

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device',required=True)
    parser.add_argument('--fixture',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--restart-target',required=True,action='store_true')
    parser.add_argument('--observe-seconds',type=int,default=30,
                        help='Require the same process to remain alive after the native result (0..120)')
    args=parser.parse_args()
    if not 0<=args.observe_seconds<=120: parser.error('Observation must be 0..120 seconds')
    fixture=json.loads(args.fixture.read_text())
    package,module=fixture['package'],fixture['module_package']
    for value in [package,module]:
        if not re.fullmatch(r'[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+',value): raise ValueError('Invalid fixture scope')
    if not module.startswith('org.template.lifecycle.run') or fixture['marker']!='.'+module: raise ValueError('Not a disposable lifecycle fixture')
    prefix=f'/data/user/0/{package}/files/{fixture["marker"]}'
    if fixture['resultFile']!=prefix+'.result.json': raise ValueError('Unexpected result path')
    apk=Path(fixture['apk'])
    if hashlib.sha256(apk.read_bytes()).hexdigest()!=fixture['apkSha256']: raise ValueError('Fixture APK changed')
    def adb(*parts,check=True):
        result=subprocess.run(['adb','-s',args.device,*map(str,parts)],capture_output=True,text=True,timeout=45)
        if check and result.returncode: raise RuntimeError(result.stdout+result.stderr)
        return result.stdout.strip()
    def root(command,check=True): return adb('shell','su','-c',shlex.quote(command),check=check)
    def vector(command):
        value=json.loads(root('/data/adb/lspd/cli '+command+' --json'))
        if not value.get('success'): raise RuntimeError(str(value))
        return value
    result={'fixture':fixture,'device':args.device,'startedUnixNs':time.time_ns()}; installed=False
    try:
        if 'package:'+module in adb('shell','pm','list','packages',module): raise ValueError('Fixture is already installed')
        result['install']=adb('install','-r',apk); installed=True
        result['enable']=vector('modules enable '+module)
        result['scope']=vector('scope set '+module+' '+package+'/0')
        activity=adb('shell','cmd','package','resolve-activity','--brief',package).splitlines()[-1]
        if not activity.startswith(package+'/'): raise ValueError('Unexpected target Activity')
        result['launch']=adb('shell','am','start','-S','-W','-n',activity)
        # Some apps fork helpers that retain the parent's process name. Use the
        # fixture's own PID witness, not an assumption that pidof returns one PID.
        pid=root('cat '+shlex.quote(prefix+'.owner'),check=False)
        if not pid.isdecimal() or pid not in adb('shell','pidof',package,check=False).split():
            raise RuntimeError('No live lifecycle-owner process witness after launch')
        result['initialPid']=int(pid)
        def process_start():
            stat=root('cat /proc/'+pid+'/stat',check=False)
            fields=stat[stat.rfind(')')+2:].split()
            return fields[19] if len(fields)>19 else None
        result['processStart']=process_start()
        if not result['processStart']: raise RuntimeError('Owner process identity is unavailable')
        deadline=time.monotonic()+150
        foreground=''
        while time.monotonic()<deadline:
            text=root('cat '+shlex.quote(prefix+'.result.json'),check=False)
            if text.startswith('{'):
                result['result']=json.loads(text); break
            current=adb('shell','pidof',package,check=False)
            if pid not in current.split() or process_start()!=result['processStart']:
                result['finalPids']=current
                raise RuntimeError('Target process exited or restarted during the lifecycle test')
            request=root('cat '+shlex.quote(prefix+'.foreground'),check=False)
            if request and request!=foreground:
                if not re.fullmatch(r'resume:\d+',request): raise RuntimeError('Invalid foreground request')
                foreground=request
                launched=adb('shell','am','start','-W','-n',activity,'-f','0x10020000')
                result.setdefault('foregroundHandoffs',[]).append({'request':request,'launch':launched})
            time.sleep(.5)
        else: raise RuntimeError('No lifecycle result within 150 seconds')
        if not result['result'].get('passed'): raise RuntimeError('Lifecycle test reported failure')
        observed=time.monotonic()
        while time.monotonic()-observed<args.observe_seconds:
            current=adb('shell','pidof',package,check=False)
            if pid not in current.split() or process_start()!=result['processStart']:
                result['postResultObservationSeconds']=time.monotonic()-observed
                raise RuntimeError('Lifecycle checks passed but the owner process exited during the observation window')
            time.sleep(.5)
        result['postResultObservationSeconds']=time.monotonic()-observed
    except Exception as error:
        result['error']=str(error)
    finally:
        result['events']=root('cat '+shlex.quote(prefix+'.events'),check=False)
        filters=['--pid='+str(result['initialPid'])] if result.get('initialPid') else []
        result['log']=adb('logcat','-d',*filters,'-s','GuestLifecycle:V','GuestLifecycleJava:V',check=False)
        if result.get('error'):
            result['processExitInfo']=adb('shell','dumpsys','activity','exit-info',package,check=False)
        screenshot=subprocess.run(['adb','-s',args.device,'exec-out','screencap','-p'],capture_output=True,timeout=30)
        if screenshot.returncode==0:
            args.output.parent.mkdir(parents=True,exist_ok=True)
            args.output.with_suffix('.png').write_bytes(screenshot.stdout)
        if installed:
            for key,action in [('disable',lambda:vector('modules disable '+module)),
                ('stop',lambda:adb('shell','am','force-stop',package)),
                ('removeFiles',lambda:root('rm -f '+' '.join(shlex.quote(prefix+suffix) for suffix in ['.events','.command','.result.json','.tmp','.owner','.foreground']))),
                ('uninstall',lambda:adb('uninstall',module))]:
                try: result[key]=action()
                except Exception as error: result.setdefault('cleanupErrors',{})[key]=str(error)
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))
    return 1 if result.get('error') or result.get('cleanupErrors') else 0

if __name__=='__main__': raise SystemExit(main())
