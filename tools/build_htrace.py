#!/usr/bin/env python3
"""Build an external diagnostic provider from pinned local source checkouts.

Archives committed source into a new directory, leaving both checkouts unchanged.
The resulting executable is never included in the Android module.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import zipfile

HTRACE='2ef2a73f862fc76d18dd27e16ed4a615aa904003'
CAPSTONE='b2bf6327b5c7dc43829130b7ccdb02ef9a65a990'
PATCH=Path(__file__).resolve().parent/'integrations/libhoudinitrace.patch'


def archive(repo, revision, destination):
    actual=subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'],text=True).strip()
    if actual!=revision:
        raise ValueError(f'Expected pinned source commit {revision}; found {actual}')
    data=subprocess.check_output(['git','-C',str(repo),'archive','--format=zip',revision])
    destination.mkdir(parents=True)
    with zipfile.ZipFile(io.BytesIO(data)) as source:
        for entry in source.infolist():
            if not (destination/entry.filename).resolve().is_relative_to(destination.resolve()):
                raise ValueError('Archive path escaped the build workspace')
        source.extractall(destination)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True,help='Local pinwhell/libhoudinitrace checkout')
    p.add_argument('--capstone',type=Path,required=True,help='Local capstone-engine/capstone checkout')
    p.add_argument('--ndk',type=Path,required=True)
    p.add_argument('--cmake',default='cmake')
    p.add_argument('--ninja',default='ninja')
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    work=a.output.resolve()
    work.mkdir(parents=True,exist_ok=False)
    src=work/'source'
    archive(a.source,HTRACE,src)
    archive(a.capstone,CAPSTONE,src/'capstone')
    subprocess.run(['git','apply','--check',str(PATCH)],cwd=src,check=True)
    subprocess.run(['git','apply',str(PATCH)],cwd=src,check=True)
    with (work/'build.log').open('w') as log:
        def run(*args):
            subprocess.run(list(map(str,args)),stdout=log,stderr=subprocess.STDOUT,check=True)
        run(a.cmake,'-S',src,'-B',work/'build','-G','Ninja','-DCMAKE_BUILD_TYPE=Release',
            '-DANDROID_ABI=x86_64','-DANDROID_PLATFORM=android-28','-DANDROID_STL=c++_static',
            '-DCMAKE_MAKE_PROGRAM='+str(a.ninja),
            '-DCMAKE_TOOLCHAIN_FILE='+str(a.ndk.resolve()/'build/cmake/android.toolchain.cmake'))
        run(a.cmake,'--build',work/'build','--parallel','4')
    binary=work/'build/htrace'
    receipt={'schema':1,'htraceCommit':HTRACE,'capstoneCommit':CAPSTONE,
             'patchSha256':hashlib.sha256(PATCH.read_bytes()).hexdigest(),
             'binary':str(binary),'binarySha256':hashlib.sha256(binary.read_bytes()).hexdigest(),
             'ndk':(a.ndk/'source.properties').read_text(),
             'scope':'External diagnostic dependency; not linked or packaged in the module'}
    (work/'build.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(binary)


if __name__=='__main__':
    main()
