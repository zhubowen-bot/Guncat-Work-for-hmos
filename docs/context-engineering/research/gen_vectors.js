const crypto = require('crypto');

const tbl = new Int32Array(256);
for (let i = 0; i < 256; i++) {
  let c = i;
  for (let k = 0; k < 8; k++) c = (c & 1) ? (0x82F63B78 ^ (c >>> 1)) : (c >>> 1);
  tbl[i] = c;
}
function crc32c(buf) {
  let c = 0xFFFFFFFF;
  for (const b of buf) c = tbl[(c ^ b) & 0xFF] ^ (c >>> 8);
  return (c ^ 0xFFFFFFFF) >>> 0;
}
function crc32Iso(buf) {
  let c = 0xFFFFFFFF;
  for (const b of buf) {
    c ^= b;
    for (let k = 0; k < 8; k++) c = (c & 1) ? (0xEDB88320 ^ (c >>> 1)) : (c >>> 1);
  }
  return (c ^ 0xFFFFFFFF) >>> 0;
}
function hex(b) { return Buffer.from(b).toString('hex'); }
function makeHeader(seq, payload, ts, txnIdHex, txnIndex, txnLast, recordType) {
  const h = Buffer.alloc(64);
  h.writeUInt32LE(0x47435458, 0);
  h.writeUInt16LE(2, 4);
  h.writeUInt16LE(64, 6);
  h.writeBigUInt64LE(BigInt(seq), 8);
  h.writeBigUInt64LE(BigInt(payload.length), 16);
  h.writeBigUInt64LE(BigInt(ts), 24);
  h.writeUInt32LE(crc32Iso(h.subarray(0, 32)), 32);
  h.writeUInt32LE(crc32Iso(payload), 36);
  Buffer.from(txnIdHex, 'hex').copy(h, 40);
  h.writeUInt32LE(txnIndex, 56);
  h.writeUInt8(txnLast, 60);
  h.writeUInt8(recordType, 61);
  h.writeUInt16LE(0, 62);
  return h;
}
function chain(prev, h, payload) {
  return crypto.createHash('sha256').update(Buffer.concat([prev, h.subarray(0, 32), payload])).digest();
}
const txnId = '000102030405060708090a0b0c0d0e0f';
const payload1 = Buffer.from('{"convId":"c1","kind":"user","text":"hello"}', 'utf8');
const payload1Hash = crypto.createHash('sha256').update(payload1).digest('hex');
const genesis = Buffer.alloc(32);
const payload2 = Buffer.from('{"chainAnchor":"' + hex(genesis) + '","payloadHash":"' + payload1Hash + '","recordSeqs":[1],"txnId":"' + txnId + '"}', 'utf8');
const h1 = makeHeader(1, payload1, 1767100000000, txnId, 0, 0, 10);
const c1 = chain(genesis, h1, payload1);
const h2 = makeHeader(2, payload2, 1767100000001, txnId, 1, 1, 255);
const c2 = chain(c1, h2, payload2);
const out = {
  crc32Iso_123456789: (crc32Iso(Buffer.from('123456789')) >>> 0).toString(16).padStart(8, '0'),
  crc32c_123456789: (crc32c(Buffer.from('123456789')) >>> 0).toString(16).padStart(8, '0'),
  payload1: payload1.toString(),
  payload1_len: payload1.length,
  payload1_sha256: payload1Hash,
  payload1_crc32: (crc32Iso(payload1) >>> 0).toString(16).padStart(8, '0'),
  payload2: payload2.toString(),
  payload2_len: payload2.length,
  payload2_crc32: (crc32Iso(payload2) >>> 0).toString(16).padStart(8, '0'),
  h1_0_32: hex(h1.subarray(0, 32)),
  h1: hex(h1),
  chain1: hex(c1),
  frame1: hex(Buffer.concat([h1, payload1, c1])),
  h2_0_32: hex(h2.subarray(0, 32)),
  chain2: hex(c2),
  frame2: hex(Buffer.concat([h2, payload2, c2])),
};
console.log(JSON.stringify(out, null, 2));
