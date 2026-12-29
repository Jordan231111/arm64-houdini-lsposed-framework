#!/usr/bin/env python3
"""Build a uniquely configured Vector diagnostic module; do not install or launch apps."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'))
from shared_signing import signing_environment


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--package',required=True)
    p.add_argument('--engine-library',required=True)
    p.add_argument('--family',required=True,choices=['custom','unreal','il2cpp'])
    p.add_argument('--managed',action='store_true',help='Use observed IL2CPP readiness and real managed framework calls')
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    if a.managed and a.family!='il2cpp': p.error('--managed requires --family il2cpp')
    if not re.fullmatch(r'[A-Za-z0-9_.+-]+\.so',a.engine_library): p.error('Use an exact library basename')
    work=a.output.resolve(); work.mkdir(parents=True,exist_ok=False)
    module=work/'module'
    generated=shutil.ignore_patterns('.git','.gradle','build','.cxx','artifacts','__pycache__')
    def ignore(directory,names):
        skipped=generated(directory,names)
        if Path(directory).resolve()==work.parent: skipped.add(work.name)
        return skipped
    shutil.copytree(ROOT,module,ignore=ignore)
    module_id='org.template.engine.run'+uuid.uuid4().hex[:12]
    env=signing_environment()
    with (work/'build.log').open('w') as log:
        def run(*parts):
            subprocess.run(list(map(str,parts)),cwd=module,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
        run(sys.executable,module/'tools/configure-template.py','--package',module_id,'--name','Guest Engine QA',
            '--target',a.package,'--author','Fixture','--native-lib','guest_engine_qa')
        cpp=module/'app/src/main/cpp'
        sources=['guest_inspect.cpp'] if a.managed else ['guest_engine_probe.cpp','guest_hook_probe.cpp']
        for name in sources:
            shutil.copyfile(ROOT/'tests/device'/name,cpp/name)
        cmake=cpp/'CMakeLists.txt'
        cmake.write_text(cmake.read_text()+'\ntarget_sources(guest_engine_qa PRIVATE '+sources[0]+')\n')
        probe=cpp/sources[0]
        probe.write_text('#define GUEST_ENGINE_LIBRARY "'+a.engine_library+'"\n'+
                         ('#define GUEST_PROBE_MANAGED 1\n' if a.managed else '')+probe.read_text())
        (cpp/'module_features.cpp').write_text('''#include "module_features.h"
#include "guest_library_watch.h"
#include <jni.h>
#include <android/log.h>
#include <fstream>
extern "C" jlong guest_probe(JNIEnv*,jclass);
namespace module_features {
features::Runtime& runtime() { static features::Runtime instance({}); return instance; }
void start(const std::string&,const std::string& data) {
  static auto* watch=new guest::LibraryWatch;
  std::string error;
  if(!watch->start("'''+a.engine_library+'''",[data](const auto& image) {
    std::string result=image.valid?reinterpret_cast<const char*>(guest_probe(nullptr,nullptr)):
      "{\\"error\\":\\"Ambiguous guest engine image\\"}";
    std::ofstream(data+"/files/.'''+module_id+'''.json")<<result<<'\\n';
    __android_log_print(ANDROID_LOG_INFO,"GuestEngine","%s",result.c_str());
  },error)) throw std::runtime_error(error);
}
}
''')
        if a.managed:
            adapter=cpp/'module_features.cpp'
            body=adapter.read_text().replace('#include "guest_library_watch.h"','#include "il2cpp_observer.h"')
            body=body.replace('  static auto* watch=new guest::LibraryWatch;\n','')
            body=body.replace('if(!watch->start("'+a.engine_library+'",[data](const auto& image) {',
                              'if(!il2cpp::start_observer("'+a.engine_library+'",error,[data](auto&) {')
            body=body.replace('std::string result=image.valid?reinterpret_cast<const char*>(guest_probe(nullptr,nullptr)):\n      "{\\"error\\":\\"Ambiguous guest engine image\\"}";',
                              'std::string result=reinterpret_cast<const char*>(guest_probe(nullptr,nullptr));')
            body=body.replace('  },error))','  }))')
            adapter.write_text(body)
        run(module/('gradlew.bat' if os.name=='nt' else 'gradlew'),':app:assembleRelease')
    apk=module/'app/build/outputs/apk/release/app-release.apk'
    record={'module_package':module_id,'package':a.package,'engine_library':a.engine_library,'family':a.family,'managed':a.managed,
            'apk':str(apk),'apkSha256':hashlib.sha256(apk.read_bytes()).hexdigest(),
            'resultFile':'/data/user/0/'+a.package+'/files/.'+module_id+'.json'}
    (work/'fixture.json').write_text(json.dumps(record,indent=2)+'\n')
    print(json.dumps(record,indent=2))


if __name__=='__main__': main()
