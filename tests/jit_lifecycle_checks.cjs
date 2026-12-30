const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
let sent = 0;
const context = vm.createContext({
  rpc: {}, send() { sent++; }, Interceptor: {flush() {}},
  ptr: data => ({readByteArray: size => Uint8Array.from(data.slice(0, size)).buffer})
});
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), context);
const input = Array.from({length:256}, (_, value) => value);
context.input = input;
assert.equal(vm.runInContext('bytes(input, input.length)', context), Buffer.from(input).toString('hex'));
assert.equal(vm.runInContext('bytes([], 0)', context), '');
// Multiple complete wraps: only the newest retired IDs survive; an unrelated
// active token is never evicted by the bounded retirement history.
vm.runInContext(`
  running=true;
  const active={id:'active',key:'active',recordAddress:'active',status:'active'};
  tokens.set(active.id,active);live.set(active.key,active);byRecord.set(active.recordAddress,active);
  for(let i=0;i<10000;i++) {
    const token={id:'retired:'+i,key:'key:'+i,recordAddress:'record:'+i,status:'active'};
    tokens.set(token.id,token);live.set(token.key,token);byRecord.set(token.recordAddress,token);
    retire(token,'fixture');retire(token,'duplicate');
  }
`, context);
assert.equal(sent, 10000);
assert.equal(vm.runInContext('tokens.size', context), 4097);
assert.equal(vm.runInContext('tokens.has("retired:5903")', context), false);
assert.equal(vm.runInContext('tokens.has("retired:5904") && tokens.has("retired:9999")', context), true);
assert.equal(vm.runInContext('live.size===1 && tokens.get("active").status==="active"', context), true);
context.rpc.exports.stop();
assert.equal(vm.runInContext('tokens.size+live.size+byRecord.size+retiredOrder.length+retiredCursor', context), 0);
console.log('Byte identities and bounded retirement history passed');
