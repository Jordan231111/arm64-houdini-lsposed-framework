#!/usr/bin/env python3
"""Install a prepared diagnostic through Vector, restart its target, collect and clean up."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess
import time
from android_toolchain import Toolchain,sdk_tool

ROOT=Path(__file__).resolve().parents[2]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--device',required=True)
    p.add_argument('--fixture',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--restart-target',action='store_true',required=True,help='Acknowledge the required target process restart')
    a=p.parse_args(); fixture=json.loads(a.fixture.read_text())
    module,package=fixture['module_package'],fixture['package']
    for name in (module,package):
        if not re.fullmatch(r'[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+',name): raise ValueError('Invalid fixture package')
    if not module.startswith('org.template.engine.run'): raise ValueError('Expected a disposable fixture module')
    expected='/data/user/0/'+package+'/files/.'+module+'.json'
    if fixture['resultFile']!=expected: raise ValueError('Unexpected fixture result path')
    apk=Path(fixture['apk'])
    if hashlib.sha256(apk.read_bytes()).hexdigest()!=fixture['apkSha256']: raise ValueError('Fixture APK changed')
    adb_path=sdk_tool(Toolchain(ROOT).sdk/'platform-tools','adb')
    def adb(*parts,check=True):
        done=subprocess.run([str(adb_path),'-s',a.device,*map(str,parts)],capture_output=True,text=True,timeout=40)
        if check and done.returncode: raise RuntimeError(done.stdout+done.stderr)
        return done.stdout.strip()
    def root(command,check=True): return adb('shell','su','-c',shlex.quote(command),check=check)
    def vector(command):
        result=json.loads(root('/data/adb/lspd/cli '+command+' --json'))
        if not result.get('success'): raise RuntimeError(str(result))
        return result
    receipt={'fixture':fixture,'device':a.device}; installed=False
    try:
        if 'package:'+module in adb('shell','pm','list','packages',module): raise ValueError('Fixture already installed')
        activity=adb('shell','cmd','package','resolve-activity','--brief',package).splitlines()[-1]
        if not activity.startswith(package+'/'): raise ValueError('Cannot resolve target launch activity')
        receipt['framework']=vector('status')
        receipt['install']=adb('install','--no-incremental','-t',apk); installed=True
        receipt['enable']=vector('modules enable '+module)
        receipt['scope']=vector('scope set '+module+' '+package+'/0')
        receipt['launch']=adb('shell','am','start','-S','-W','-n',activity)
        deadline=time.monotonic()+60
        while time.monotonic()<deadline:
            raw=root('cat '+shlex.quote(expected),check=False)
            if raw.startswith('{'):
                receipt['result']=json.loads(raw); break
            time.sleep(.5)
        else: raise RuntimeError('No guest-engine result within 60 seconds')
        result=receipt['result']
        passed=(all(result.get(key) for key in ['bound','primitiveInvoke','referenceInvoke','exactInt64','exceptionCaught','calibratedSlots'])
                if fixture.get('managed') else result.get('engineFound') and result.get('ownedHookChecks',{}).get('passed'))
        if not passed:
            raise RuntimeError('Guest-engine validation failed: '+str(result))
    except Exception as error:
        receipt['error']=str(error)
        receipt['crash']=adb('logcat','-d','-b','crash','-t','100',check=False)
        raise
    finally:
        if installed:
            for label,action in (
                ('disable',lambda:vector('modules disable '+module)),
                ('stop',lambda:adb('shell','am','force-stop',package)),
                ('removeResult',lambda:root('rm -f '+shlex.quote(expected))),
                ('uninstall',lambda:adb('uninstall',module))):
                try: receipt[label]=action()
                except Exception as error: receipt.setdefault('cleanupErrors',{})[label]=str(error)
        a.output.parent.mkdir(parents=True,exist_ok=True)
        a.output.write_text(json.dumps(receipt,indent=2)+'\n')
    if receipt.get('cleanupErrors'): raise RuntimeError('Fixture cleanup needs attention: '+str(receipt['cleanupErrors']))
    print(json.dumps(receipt,indent=2))


if __name__=='__main__': main()
