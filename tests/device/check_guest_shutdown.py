#!/usr/bin/env python3
"""Check real Unity shutdown drains and fresh-process readiness via a QA module."""
import argparse,hashlib,json,re,shlex,subprocess,time
from pathlib import Path

def main():
    if not __debug__:raise SystemExit('Acceptance requires assertions')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--device',required=True);p.add_argument('--fixture',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--restart-target',action='store_true',required=True)
    p.add_argument('--cycles',type=int,default=2)
    a=p.parse_args()
    if not 1<=a.cycles<=10:p.error('Require 1..10 cycles')
    fixture=json.loads(a.fixture.read_text());package=fixture['package'];module=fixture['module_package']
    if fixture.get('kind')!='shutdown' or not re.fullmatch(r'org\.template\.lifecycle\.run[0-9a-f]{12}',module):raise ValueError('Not an owned shutdown fixture')
    if not re.fullmatch(r'[\w.]+',package) or fixture['marker']!='.'+module:raise ValueError('Invalid fixture scope')
    apk=Path(fixture['apk'])
    if hashlib.sha256(apk.read_bytes()).hexdigest()!=fixture['apkSha256']:raise ValueError('Fixture APK changed')
    prefix=f'/data/user/0/{package}/files/{fixture["marker"]}'
    def adb(*parts,check=True):return subprocess.run(['adb','-s',a.device,*map(str,parts)],capture_output=True,text=True,timeout=40,check=check).stdout.strip()
    def root(*parts,check=True):return adb('exec-out','su','-c',shlex.join(map(str,parts)),check=check)
    def vector(*parts):
        result=json.loads(root('/data/adb/lspd/cli',*parts,'--json'))
        if not result.get('success'):raise RuntimeError(str(result))
        return result
    def remove_files():return root('rm','-f',*[prefix+suffix for suffix in ['.events','.command','.result.json','.tmp','.request.tmp','.owner','.foreground']])
    result={'passed':False,'fixture':fixture,'device':a.device,'cycles':[]};installed=False
    try:
        if 'package:'+module in adb('shell','pm','list','packages',module):raise ValueError('QA module already installed')
        result['install']=adb('install','-r',apk);installed=True
        result['enable']=vector('modules','enable',module);result['scope']=vector('scope','set',module,package+'/0')
        activity=adb('shell','cmd','package','resolve-activity','--brief',package).splitlines()[-1]
        if not activity.startswith(package+'/'):raise ValueError('Unexpected Activity')
        for index in range(a.cycles):
            remove_files();item={'cycle':index};result['cycles'].append(item)
            item['launch']=adb('shell','am','start','-S','-W','-n',activity)
            pid=root('cat',prefix+'.owner',check=False)
            assert pid.isdecimal() and pid in adb('shell','pidof',package,check=False).split(),'No live fixture owner'
            item['pid']=int(pid);item['stat']=root('cat',f'/proc/{pid}/stat')
            end=time.monotonic()+65
            while time.monotonic()<end:
                text=root('cat',prefix+'.result.json',check=False)
                if text.startswith('{'):item['native']=json.loads(text)
                alive=pid in adb('shell','pidof',package,check=False).split()
                if not alive:item['exited']=True;break
                if item.get('native',{}).get('passed') is False:break
                time.sleep(.2)
            item['events']=root('cat',prefix+'.events',check=False)
            item['log']=adb('logcat','-d','--pid='+pid,'-s','GuestLifecycle:V','GuestLifecycleJava:V',check=False)
            assert item.get('native',{}).get('passed'), 'No successful real shutdown drain witness'
            assert item.get('exited') and 'quit-request:' in item['events'],'Activity quit did not end the process'
            assert all(old['pid']!=item['pid'] for old in result['cycles'][:-1]),'Process identity did not change'
        result['passed']=True
    except Exception as error:result['error']=str(error)
    finally:
        if installed:
            for name,action in [('disable',lambda:vector('modules','disable',module)),('stop',lambda:adb('shell','am','force-stop',package)),
                                ('removeFiles',remove_files),('uninstall',lambda:adb('uninstall',module))]:
                try:result[name]=action()
                except Exception as error:result.setdefault('cleanupErrors',{})[name]=str(error)
        a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'passed':result['passed'],'cycles':len(result['cycles']),'error':result.get('error')}))
    return 0 if result['passed'] and not result.get('cleanupErrors') else 1
if __name__=='__main__':raise SystemExit(main())
