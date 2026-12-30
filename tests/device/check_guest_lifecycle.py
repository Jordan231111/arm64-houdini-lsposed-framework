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
    args=parser.parse_args()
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
    result={'fixture':fixture,'device':args.device}; installed=False
    try:
        if 'package:'+module in adb('shell','pm','list','packages',module): raise ValueError('Fixture is already installed')
        result['install']=adb('install','-r',apk); installed=True
        result['enable']=vector('modules enable '+module)
        result['scope']=vector('scope set '+module+' '+package+'/0')
        activity=adb('shell','cmd','package','resolve-activity','--brief',package).splitlines()[-1]
        if not activity.startswith(package+'/'): raise ValueError('Unexpected target Activity')
        result['launch']=adb('shell','am','start','-S','-W','-n',activity)
        deadline=time.monotonic()+150
        while time.monotonic()<deadline:
            text=root('cat '+shlex.quote(prefix+'.result.json'),check=False)
            if text.startswith('{'):
                result['result']=json.loads(text); break
            time.sleep(.5)
        else: raise RuntimeError('No lifecycle result within 150 seconds')
        if not result['result'].get('passed'): raise RuntimeError('Lifecycle test reported failure')
    except Exception as error:
        result['error']=str(error)
    finally:
        result['events']=root('cat '+shlex.quote(prefix+'.events'),check=False)
        result['log']=adb('logcat','-d','-s','GuestLifecycle:V','GuestLifecycleJava:V',check=False)
        if installed:
            for key,action in [('disable',lambda:vector('modules disable '+module)),
                ('stop',lambda:adb('shell','am','force-stop',package)),
                ('removeFiles',lambda:root('rm -f '+' '.join(shlex.quote(prefix+suffix) for suffix in ['.events','.command','.result.json','.tmp','.owner']))),
                ('uninstall',lambda:adb('uninstall',module))]:
                try: result[key]=action()
                except Exception as error: result.setdefault('cleanupErrors',{})[key]=str(error)
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))
    return 1 if result.get('error') or result.get('cleanupErrors') else 0

if __name__=='__main__': raise SystemExit(main())
