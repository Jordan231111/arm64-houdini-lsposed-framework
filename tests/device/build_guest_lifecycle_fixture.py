#!/usr/bin/env python3
"""Build an isolated, generic Unity lifecycle fixture with an explicit QA identity."""
import argparse,hashlib,json,os,re,shutil,subprocess,sys,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package',required=True)
    parser.add_argument('--qa-signing',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--observer-failure',action='store_true',help='Inject an on-ready callback failure while a real managed scope is active')
    mode.add_argument('--shutdown',action='store_true',help='Observe real engine shutdown with a held managed lease and root')
    args=parser.parse_args()
    if not re.fullmatch(r'[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+',args.package): parser.error('Invalid target package')
    work=args.output.resolve(); work.mkdir(parents=True,exist_ok=False)
    module=work/'module'
    shutil.copytree(ROOT,module,ignore=shutil.ignore_patterns('.git','.gradle','build','.cxx','artifacts','__pycache__','local.properties'))
    profile=args.qa_signing.resolve()
    signing=json.loads(profile.read_text())
    (module/'gradle/signing-certificate.sha256').write_text(signing['certificateSha256']+'\n')
    module_id='org.template.lifecycle.run'+uuid.uuid4().hex[:12]
    marker='.'+module_id
    env={**os.environ,'ANDROID_SIGNING_PROFILE':str(profile),'PYTHONUTF8':'1'}
    with (work/'build.log').open('w') as log:
        def run(*parts): subprocess.run(list(map(str,parts)),cwd=module,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
        run(sys.executable,module/'tools/configure-template.py','--package',module_id,'--name','Guest Lifecycle QA',
            '--target',args.package,'--native-lib','guest_lifecycle_qa')
        config=next((module/'app/src/main/java').rglob('TemplateConfig.java'))
        (config.parent/'ModuleFeatures.java').write_text((ROOT/'tests/device/UnityLifecycleFeatures.java').read_text().replace(
            'com.template.lsposed',module_id).replace('__LIFECYCLE_MARKER__',marker))
        cpp=module/'app/src/main/cpp/module_features.cpp'
        source='guest_shutdown_probe.cpp' if args.shutdown else ('guest_observer_failure_probe.cpp' if args.observer_failure else 'guest_lifecycle_probe.cpp')
        cpp.write_text('#define GUEST_LIFECYCLE_MARKER "'+marker+'"\n'+(ROOT/'tests/device'/source).read_text())
        run(module/('gradlew.bat' if os.name=='nt' else 'gradlew'),':app:assembleRelease')
    apk=module/'app/build/outputs/apk/release/app-release.apk'
    record={'schema':1,'kind':'shutdown' if args.shutdown else ('observer-failure' if args.observer_failure else 'retained-lifecycle'),
            'module_package':module_id,'package':args.package,'marker':marker,
            'apk':str(apk),'apkSha256':hashlib.sha256(apk.read_bytes()).hexdigest(),
            'resultFile':f'/data/user/0/{args.package}/files/{marker}.result.json'}
    (work/'fixture.json').write_text(json.dumps(record,indent=2)+'\n')
    print(json.dumps(record,indent=2))

if __name__=='__main__': main()
