// Optional host-x86 diagnostic agent. Never loaded by or linked into the module.
'use strict';
let running=false, broken=false, sequence=0, writers=0, nextToken=1;
let observerId=null,initialized=false;
let bridge=null,tcb=null,profile=null,selection=[];
let capacity=16384,scanKind=0,scanBucket=0;
const eventLimit=100000;
let scanShape=null;
const retiredOrder=[];
let retiredCursor=0;
const listeners=[],live=new Map(),byRecord=new Map(),tokens=new Map();
const hexBytes=Array.from({length:256},(_,value)=>value.toString(16).padStart(2,'0'));
function bytes(address,size) {
  const data=new Uint8Array(ptr(address).readByteArray(size));let value='';
  for(let i=0;i<data.length;i++) value+=hexBytes[data[i]];
  return value;
}
function noteId(module) {
  const base=module.base;
  if(bytes(base,7)!=='7f454c46020101'||base.add(18).readU16()!==62) throw new Error('Expected host ELF64');
  const offset=base.add(32).readU64().toNumber(),size=base.add(54).readU16(),count=base.add(56).readU16();
  if(offset>1048576||size<56||size>128||count>1024) throw new Error('Invalid ELF headers');
  for(let i=0;i<count;i++) {
    const header=base.add(offset+i*size);
    if(header.readU32()!==4) continue;
    const start=header.add(16).readU64().toNumber(),length=header.add(32).readU64().toNumber();
    if(length>65536||start+length>module.size) continue;
    for(let at=0;at+12<=length;) {
      const item=base.add(start+at),name=item.readU32(),desc=item.add(4).readU32(),kind=item.add(8).readU32();
      const data=at+12+((name+3)&~3),next=data+((desc+3)&~3);
      if(next>length||next<=at) break;
      if(kind===3&&name===4&&desc>0&&desc<=64&&bytes(item.add(12),4)==='474e5500') return bytes(base.add(start+data),desc);
      at=next;
    }
  }
  throw new Error('Missing loaded build identity');
}
function emit(kind,value={}) {
  if(sequence>=eventLimit&&kind!=='error') {fail('Observer event limit reached; start a new session');return;}
  send({kind,observerId,sequence:++sequence,timeMs:Date.now(),...value});
}
function interested(guest) {return selection.some(r=>guest.compare(r.start)>=0&&guest.compare(r.end)<0);}
function key(guest,kind) {return guest.toString()+':'+kind;}
function retire(token,reason,details={}) {
  if(!token||token.status!=='active') return;
  token.status='retired';token.reason=reason;
  if(live.get(token.key)===token) live.delete(token.key);
  if(byRecord.get(token.recordAddress)===token) byRecord.delete(token.recordAddress);
  emit('retired',{token:token.id,guestPc:token.guestPc,hostEntry:token.hostEntry,recordAddress:token.recordAddress,reason,...details});
  if(retiredOrder.length<4096) retiredOrder.push(token.id);
  else {
    tokens.delete(retiredOrder[retiredCursor]);
    retiredOrder[retiredCursor]=token.id;
    retiredCursor=(retiredCursor+1)%4096;
  }
}
function fail(error) {
  if(broken) return;
  broken=true;
  for(const token of Array.from(live.values())) retire(token,'observer-error');
  emit('error',{error:String(error)});
}
function recordAt(address,expectedGuest=null) {
  const record=ptr(address),before=bytes(record,24),guest=record.add(8).readPointer(),host=record.add(16).readPointer();
  if(guest.isNull()||host.isNull()||!guest.and(3).isNull()||(expectedGuest&&!guest.equals(expectedGuest))) return null;
  if(bytes(host,6)!=='c785300b0000'||!tcb.base.add(host.add(6).readU32()).equals(record)) return null;
  if(bytes(record,24)!==before) return null;
  return {recordAddress:record.toString(),guestPc:guest.toString(),hostEntry:host.toString(),recordBytes:before,
          hostHead:bytes(host,10),granularity:'entry'};
}
function membership(guest,kind) {
  const root=bridge.base.add(profile.mapRootRva).readPointer();
  if(root.isNull()) return null;
  const offset=kind?64:24,shift=root.add(offset).readU32(),count=root.add(offset+8).readU64();
  const countNumber=count.toNumber();
  if(shift>63||countNumber<1||countNumber>1048576||(countNumber&(countNumber-1))) throw new Error('Unsupported cache map shape');
  const value=uint64(guest.toString());
  const index=value.shr(shift).add(value).add(value.shr(12)).and(count.sub(1)).toNumber();
  const bucket=root.add(offset+16).readPointer().add(index*40);
  const head=bucket.add(32).readPointer();let node=head;
  const visited=new Set();
  for(let i=0;!node.isNull()&&i<4096;i++) {
    const address=node.toString();if(visited.has(address)) throw new Error('Cyclic cache bucket');visited.add(address);
    if(node.readPointer().equals(guest)) {
      const result=node.add(8).readPointer();
      if(!bucket.add(32).readPointer().equals(head)) return null;
      return result;
    }
    node=node.add(16).readPointer();
  }
  if(!node.isNull()) throw new Error('Cache bucket bound exceeded');
  return null;
}
function publish(guest,record,kind,origin) {
  if(origin==='scan'||origin==='lookup-revalidation') {
    const existing=live.get(key(guest,kind));
    const current=existing?recordAt(record,guest):null;
    if(current&&existing.recordAddress===current.recordAddress&&existing.hostEntry===current.hostEntry&&
       existing.recordBytes.slice(16)===current.recordBytes.slice(16)) return existing;
  }
  const previous=byRecord.get(record.toString());
  if(previous) retire(previous,'record-republished',{newGuestPc:guest.toString()});
  if(!interested(guest)) return null;
  const current=membership(guest,kind);
  if(!current||!current.equals(record)) return null;
  const value=recordAt(record,guest);if(!value) return null;
  if(live.size>=capacity) throw new Error('Selected mapping capacity exceeded; narrow the guest ranges');
  const entryKey=key(guest,kind);retire(live.get(entryKey),'entry-replaced');
  const token={...value,id:observerId+':'+nextToken++,key:entryKey,mapKind:kind,status:'active',origin};
  live.set(entryKey,token);byRecord.set(value.recordAddress,token);tokens.set(token.id,token);
  emit('published',{...token});return token;
}
function inspect(token) {
  if(!token||token.status!=='active'||broken||!running) return {valid:false,token:token?token.id:null,reason:token?token.reason:'unknown-token'};
  if(writers) return {valid:false,token:token.id,reason:'mutation-in-flight',transient:true};
  const guest=ptr(token.guestPc),record=ptr(token.recordAddress),member=membership(guest,token.mapKind);
  const current=member&&member.equals(record)?recordAt(record,guest):null;
  // The first eight bytes contain mutable cache bookkeeping. The guest/host
  // pair, reciprocal entry marker and live map membership establish identity.
  if(!current||current.hostEntry!==token.hostEntry||current.recordBytes.slice(16)!==token.recordBytes.slice(16)) {
    retire(token,'identity-or-membership-changed');
    return {valid:false,token:token.id,reason:token.reason};
  }
  return {valid:true,...token};
}
function close() {
  if(!running&&listeners.length===0) return {stopped:true,sequence};
  running=false;
  const invalidated=live.size;
  live.clear();byRecord.clear();tokens.clear();retiredOrder.length=0;retiredCursor=0;
  for(const listener of listeners.splice(0)) listener.detach();
  Interceptor.flush();
  emit('stopped',{hooksRemaining:listeners.length,invalidatesAll:true,invalidated});
  return {stopped:true,sequence};
}
rpc.exports={
  start(config) {
    if(initialized) throw new Error('Use a fresh script for a new observer lifetime');
    if(!/^[0-9a-f]{32}$/.test(config.observerId)) throw new Error('Missing unique observer identity');
    observerId=config.observerId;
    if(Process.arch!=='x64'||Process.pointerSize!==8) throw new Error('This profile requires host x86_64');
    profile=config.profile;
    if(profile.schema!==1||profile.recordSize!==24||profile.hostArchitecture!=='x64'||
       !Array.isArray(profile.hooks)||profile.hooks.length!==4||
       ['publish','remove','releaseBlock','rewriteRecord'].some(kind=>profile.hooks.filter(s=>s.kind===kind).length!==1))
      throw new Error('Unsupported cache lifecycle profile');
    selection=config.ranges.map(r=>({start:ptr(r.start),end:ptr(r.end)}));
    if(selection.length<1||selection.length>64||selection.some(r=>r.start.compare(r.end)>=0)) throw new Error('Invalid guest selection');
    capacity=config.maxEntries||16384;
    if(!Number.isInteger(capacity)||capacity<1||capacity>131072) throw new Error('Invalid mapping capacity');
    bridge=Process.getModuleByName('libhoudini.so');tcb=Process.getModuleByName('libtcb.so');
    if(noteId(bridge)!==profile.houdiniBuildId||noteId(tcb)!==profile.tcbBuildId) throw new Error('Unreviewed translator build');
    for(const proof of config.imageProof||[]) {
      if(!/^(?:[0-9a-f]{2}){1,128}$/.test(proof.bytes)||bytes(ptr(proof.address),proof.bytes.length/2)!==proof.bytes)
        throw new Error('Loaded guest image identity differs');
    }
    for(const site of profile.hooks) if(bytes(bridge.base.add(site.rva),16)!==site.bytes) throw new Error('Cache hook bytes differ: '+site.kind);
    initialized=true;running=true;
    try {
      for(const site of profile.hooks) listeners.push(Interceptor.attach(bridge.base.add(site.rva),{
        onEnter(args) {
          this.owned=false;if(!running||broken) return;
          this.owned=true;this.ids=[];writers++;const savedErrno=this.errno;
          try {
            this.guest=args[0];this.record=args[1];this.kind=args[2].toInt32()!==0?1:0;
            if(site.kind==='publish') {
              retire(live.get(key(this.guest,this.kind)),'publication-started',{threadId:this.threadId});
              retire(byRecord.get(this.record.toString()),'record-reused',{threadId:this.threadId});
            } else if(site.kind==='remove') {
              for(const kind of [0,1]) retire(live.get(key(this.guest,kind)),'entry-removal',{threadId:this.threadId});
            } else if(site.kind==='rewriteRecord') retire(byRecord.get(args[1].toString()),'record-rewrite',{threadId:this.threadId});
            else if(site.kind==='releaseBlock') {
              const count=(args[0].add(5).readU8()&0xf0)>>>4;
              for(let i=0;i<count;i++) {
                const record=args[0].add(32+24*i),token=byRecord.get(record.toString());
                if(token) {this.ids.push(token.id);retire(token,'block-release-started',{threadId:this.threadId});}
              }
            }
          } catch(error) {fail(error);} finally {this.errno=savedErrno;}
        },
        onLeave(_) {
          if(!this.owned) return;
          const savedErrno=this.errno;
          try {
            if(running&&!broken&&site.kind==='publish') publish(this.guest,this.record,this.kind,'publication-callback');
            if(running&&!broken&&site.kind==='releaseBlock') for(const id of this.ids) emit('block-released',{token:id,threadId:this.threadId});
          } catch(error) {fail(error);} finally {writers--;this.errno=savedErrno;}
        }
      }));
      const seeded=[];
      for(const event of config.seeds||[]) {
        if(event.verified!==true||event.resolution!==3) throw new Error('Unqualified seed');
        const address=ptr(event.recordAddress),guest=ptr(event.recordGuestEntry);
        const current=recordAt(address,guest);
        if(!current||current.hostEntry!==event.recordHostEntry.replace(/^0x0+/,'0x')||current.recordBytes.slice(16)!==event.recordBytes.slice(16,48)) {
          // NativePointer string normalization handles padded capture addresses.
          if(!current||!ptr(current.hostEntry).equals(ptr(event.recordHostEntry))||current.recordBytes.slice(16)!==event.recordBytes.slice(16,48)) throw new Error('Seed identity changed');
        }
        let token=null;
        for(const kind of [0,1]) {const member=membership(guest,kind);if(member&&member.equals(address)) {token=publish(guest,address,kind,'seed');break;}}
        if(!token) throw new Error('Seed is absent from the current cache map');
        seeded.push(token.id);
      }
      emit('started',{pid:Process.id,hooks:listeners.length,seeded,recordSize:24});
      return {pid:Process.id,seeded,sequence};
    } catch(error) {close();throw error;}
  },
  token(id) {try {return inspect(tokens.get(id));} catch(error) {fail(error);return {valid:false,reason:'observer-error'};}},
  lookup(address,kind=0) {
    try {
      if(kind!==0&&kind!==1) throw new Error('Invalid map kind');
      const guest=ptr(address),known=inspect(live.get(key(guest,kind)));
      if(known.valid||known.transient||!running||broken) return known;
      if(writers) return {valid:false,reason:'mutation-in-flight',transient:true};
      if(!interested(guest)) return {valid:false,reason:'outside-selected-ranges'};
      // Bootstrap/reconcile from the current map without reviving an old token.
      // Its provenance is distinct from a witnessed publication callback.
      const record=membership(guest,kind);
      if(!record) return {valid:false,reason:'not-present-in-cache-map'};
      const token=publish(guest,record,kind,'lookup-revalidation');
      return token?inspect(token):{valid:false,reason:'unsupported-entry-record'};
    } catch(error) {fail(error);return {valid:false,reason:'observer-error'};}
  },
  scan() {
    if(!running||broken) throw new Error('Observer is unavailable');
    if(writers) return {complete:false,busy:true,scanKind,scanBucket};
    const begin=Date.now();let visited=0,added=0;
    try {
      const root=bridge.base.add(profile.mapRootRva).readPointer();
      if(root.isNull()) throw new Error('Cache map is unavailable');
      while(scanKind<2) {
        const offset=scanKind?64:24,count=root.add(offset+8).readU64().toNumber(),buckets=root.add(offset+16).readPointer();
        if(count<1||count>1048576||(count&(count-1))) throw new Error('Unsupported cache bucket count');
        const shape=scanKind+':'+root+':'+count+':'+buckets+':'+root.add(offset).readU32();
        if(scanShape!==shape) {scanBucket=0;scanShape=shape;}
        while(scanBucket<count) {
          let node=buckets.add(scanBucket*40+32).readPointer(),hops=0;
          while(!node.isNull()) {
            if(++hops>4096) throw new Error('Cache bucket traversal exceeded bound');
            const guest=node.readPointer(),record=node.add(8).readPointer(),next=node.add(16).readPointer();
            if(interested(guest)&&publish(guest,record,scanKind,'scan')) added++;
            node=next;visited++;
          }
          scanBucket++;
          if(Date.now()-begin>50) return {complete:false,scanKind,scanBucket,visited,added};
        }
        scanKind++;scanBucket=0;scanShape=null;
      }
      emit('scan-complete',{active:live.size});
      return {complete:true,active:live.size,visited,added};
    } catch(error) {fail(error);throw error;}
  },
  snapshot() {
    // Bound each RPC; native callbacks may be waiting to enter this JS runtime.
    // The sample is explicitly partial, never an assertion that the whole map is valid.
    const active=[],begin=Date.now(),total=live.size;
    try {
      for(const token of live.values()) {
        active.push(inspect(token));
        if(active.length>=256||Date.now()-begin>=25) break;
      }
    } catch(error) {fail(error);}
    return {running,broken,writers,sequence,active,activeTotal:total,truncated:active.length<total};
  },
  stop:close
};
