#!/usr/bin/env python3
"""Compare this checkout with an exact commit in a local universal-template clone.

Reads Git objects in one batch. Reports source differences; it does not claim ABI
or behavioral equivalence and never checks out or changes the reference repository.
"""
import argparse,hashlib,json,os,re,subprocess
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

def normalized(data):
    if b'\0' in data:return data
    try:return data.decode('utf-8').replace('\r\n','\n').encode('utf-8')
    except UnicodeDecodeError:return data

def reference_files(reference,revision):
    if not re.fullmatch(r'[0-9a-fA-F]{40}',revision):raise ValueError('Supply the full upstream commit ID')
    command=['git','-C',str(reference)]
    # Explicitly preserve empty Git configuration values. On Windows, restoring
    # os.environ through putenv may remove them from the inherited native block.
    environment=dict(os.environ)
    if subprocess.check_output([*command,'cat-file','-t',revision],env=environment).strip()!=b'commit':
        raise ValueError('The upstream identity must be a commit object')
    tree=subprocess.check_output([*command,'ls-tree','-rz','--long','--full-tree',revision],env=environment)
    entries=[]
    for row in tree.split(b'\0'):
        if not row:continue
        metadata,path=row.split(b'\t',1);mode,kind,oid,size=metadata.split()
        if kind!=b'blob':raise ValueError('Submodules require a separate pinned audit')
        entries.append((mode.decode(),oid.decode(),int(size),path.decode('utf-8')))
    if not entries:raise ValueError('Reference commit contains no files')
    if len(entries)>10000 or sum(item[2] for item in entries)>64*1024*1024:
        raise ValueError('Reference exceeds the 10,000 file / 64 MiB audit bound')
    ids=list(dict.fromkeys(item[1] for item in entries))
    data=subprocess.check_output([*command,'cat-file','--batch'],input=('\n'.join(ids)+'\n').encode(),env=environment)
    objects={};offset=0
    for oid in ids:
        line=data.index(b'\n',offset);header=data[offset:line].split()
        if len(header)!=3 or header[0].decode()!=oid or header[1]!=b'blob':raise ValueError('Unexpected Git object response')
        size=int(header[2]);offset=line+1
        if offset+size>=len(data) or data[offset+size:offset+size+1]!=b'\n':raise ValueError('Truncated Git object response')
        objects[oid]=data[offset:offset+size];offset+=size+1
    if offset!=len(data):raise ValueError('Unexpected data after Git objects')
    return [(mode,name,objects[oid]) for mode,oid,_,name in entries]

def compare(root,entries):
    root=Path(root).resolve();result={'identical':[],'adapted':[],'missing':[],'details':{}}
    for mode,name,expected in entries:
        target=root/name
        if not target.parent.resolve().is_relative_to(root):raise ValueError('Reference path leaves the checkout')
        if mode=='120000' and target.is_symlink():actual=os.readlink(target).encode()
        elif target.is_symlink():raise ValueError('Unexpected working-tree symlink: '+name)
        elif not target.is_file():result['missing'].append(name);continue
        else:actual=target.read_bytes()
        same=normalized(actual)==normalized(expected)
        result['identical' if same else 'adapted'].append(name)
        result['details'][name]={'upstreamSha256':hashlib.sha256(expected).hexdigest(),
                                 'checkoutSha256':hashlib.sha256(actual).hexdigest()}
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference',type=Path,required=True)
    parser.add_argument('--revision',required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    result=compare(ROOT,reference_files(args.reference,args.revision))
    result.update(schema=1,upstreamCommit=args.revision.lower(),scope='File identity, with text line-ending normalization; not an ABI proof')
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({name:len(result[name]) for name in ['identical','adapted','missing']}))
    return 1 if result['missing'] else 0

if __name__=='__main__':raise SystemExit(main())
