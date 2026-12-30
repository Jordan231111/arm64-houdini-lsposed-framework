#!/usr/bin/env python3
"""Build the separate Android checkpoint helper; never package it in the module."""
import argparse,hashlib,json,os,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parent
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--ndk',type=Path,required=True)
    p.add_argument('--abi',choices=['x86_64','arm64-v8a'],default='x86_64')
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--test-hold-ms',type=int,default=0,help='Test-only watchdog fault injection, 0..3000 milliseconds')
    a=p.parse_args()
    if not 0<=a.test_hold_ms<=3000:p.error('Invalid test hold interval')
    work=a.output.resolve();work.mkdir(parents=True,exist_ok=False)
    prebuilt=a.ndk/'toolchains/llvm/prebuilt'
    candidates=[path for path in prebuilt.iterdir() if path.is_dir() and (path/'bin'/('clang++.exe' if os.name=='nt' else 'clang++')).is_file()]
    if len(candidates)!=1:raise ValueError('Select an NDK with one host toolchain')
    compiler=candidates[0]/'bin'/('clang++.exe' if os.name=='nt' else 'clang++')
    source=ROOT/'native/verify_snapshot.cpp'
    binary=work/'verify_snapshot'
    target='aarch64-linux-android28' if a.abi=='arm64-v8a' else 'x86_64-linux-android28'
    command=[str(compiler),'--target='+target,'-std=c++20','-O2','-Wall','-Wextra','-Werror',
             '-static-libstdc++','-DSNAPSHOT_TEST_HOLD_MS='+str(a.test_hold_ms),str(source),'-o',str(binary)]
    with (work/'build.log').open('w') as log:subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,check=True)
    record={'schema':1,'abi':a.abi,'sourceSha256':hashlib.sha256(source.read_bytes()).hexdigest(),
            'binarySha256':hashlib.sha256(binary.read_bytes()).hexdigest(),'testHoldMs':a.test_hold_ms,
            'ndk':(a.ndk/'source.properties').read_text(),'command':command}
    (work/'build.json').write_text(json.dumps(record,indent=2)+'\n')
    print(binary)
if __name__=='__main__':main()
