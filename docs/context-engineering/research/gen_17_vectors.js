const crypto = require('crypto');
const fs = require('fs');

const CRC_TABLE = new Int32Array(256);
for (let i = 0; i < 256; i++) {
  let c = i;
  for (let k = 0; k < 8; k++) {
    c = (c & 1) ? (0xEDB88320 ^ (c >>> 1)) : (c >>> 1);
  }
  CRC_TABLE[i] = c;
}

function crc32Iso(buf) {
  let c = 0xFFFFFFFF;
  for (const b of buf) c = CRC_TABLE[(c ^ b) & 0xFF] ^ (c >>> 8);
  return (c ^ 0xFFFFFFFF) >>> 0;
}

function hex(buf) {
  return Buffer.from(buf).toString('hex');
}

function u64le(value) {
  const out = Buffer.alloc(8);
  out.writeBigUInt64LE(BigInt(value), 0);
  return out;
}

function u32be(value) {
  const out = Buffer.alloc(4);
  out.writeUInt32BE(value >>> 0, 0);
  return out;
}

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
  return crypto.createHash('sha256')
    .update(Buffer.concat([prev, h, payload]))
    .digest();
}

function payloadHash(records) {
  const parts = [u32be(records.length)];
  for (const record of records) {
    parts.push(
      u64le(record.seq),
      Buffer.from([record.recordType]),
      u64le(record.payload.length),
      record.payload
    );
  }
  return crypto.createHash('sha256').update(Buffer.concat(parts)).digest('hex');
}

function makeFrame(prev, seq, payload, ts, txnId, txnIndex, txnLast, recordType) {
  const header = makeHeader(seq, payload, ts, txnId, txnIndex, txnLast, recordType);
  const tail = chain(prev, header, payload);
  return { frame: Buffer.concat([header, payload, tail]), header, tail };
}

const txnId = '000102030405060708090a0b0c0d0e0f';
const p1 = Buffer.from('{"convId":"c1","kind":"user","text":"hello"}', 'utf8');
const genesis = Buffer.alloc(32);
const commitHash = payloadHash([{ seq: 1, recordType: 10, payload: p1 }]);
const p2 = Buffer.from(
  '{"chainAnchor":"' + hex(genesis) +
  '","payloadHash":"' + commitHash +
  '","recordSeqs":[1],"txnId":"' + txnId + '"}',
  'utf8'
);
const f1 = makeFrame(genesis, 1, p1, 1767100000000, txnId, 0, 0, 10);
const f2 = makeFrame(f1.tail, 2, p2, 1767100000001, txnId, 1, 1, 255);
const cases = [];

function mutate(name, buf, expect) {
  cases.push({ name, hex: hex(buf), expect });
}

cases.push({
  name: 'base',
  frame1: hex(f1.frame),
  frame2: hex(f2.frame),
  chain1: hex(f1.tail),
  chain2: hex(f2.tail),
  payload1: p1.toString(),
  payload2: p2.toString(),
  payload1Crc32: crc32Iso(p1).toString(16).padStart(8, '0'),
  payload2Crc32: crc32Iso(p2).toString(16).padStart(8, '0'),
  commitPayloadHash: commitHash
});

for (const cut of [1, 31, 32, 63, 64, 64 + p1.length, 64 + p1.length + 31]) {
  mutate('frame1_truncate_' + cut, f1.frame.subarray(0, cut), 'no-commit');
}

let x = Buffer.from(f2.frame); x[64] ^= 1; mutate('frame2_payload_flip', x, 'bad-commit');
x = Buffer.from(f2.frame); x[32] ^= 1; mutate('frame2_headerCrc_flip', x, 'bad-frame');
x = Buffer.from(f2.frame); x[36] ^= 1; mutate('frame2_payloadCrc_flip', x, 'bad-frame');
x = Buffer.from(f2.frame); x[x.length - 1] ^= 1; mutate('frame2_chain_flip', x, 'bad-chain');

const p2a = Buffer.from(JSON.stringify({
  chainAnchor: hex(genesis),
  payloadHash: commitHash,
  recordSeqs: [1, 3],
  txnId
}));
const f2a = makeFrame(f1.tail, 2, p2a, 1767100000001, txnId, 1, 1, 255);
mutate('frame2_bad_recordSeqs', f2a.frame, 'bad-commit-binding');

const p2b = Buffer.from(JSON.stringify({
  chainAnchor: hex(genesis),
  payloadHash: commitHash.replace(/^./, commitHash[0] === '0' ? '1' : '0'),
  recordSeqs: [1],
  txnId
}));
const f2b = makeFrame(f1.tail, 2, p2b, 1767100000001, txnId, 1, 1, 255);
mutate('frame2_bad_payloadHash', f2b.frame, 'bad-commit-binding');

const p2c = Buffer.from(JSON.stringify({
  chainAnchor: '00'.repeat(32),
  payloadHash: commitHash,
  recordSeqs: [1],
  txnId
}));
const f2c = makeFrame(f1.tail, 2, p2c, 1767100000001, txnId, 1, 1, 255);
mutate('frame2_bad_chainAnchor', f2c.frame, 'bad-commit-binding');

const p3 = Buffer.from('{"convId":"c1","kind":"user","text":"stale"}', 'utf8');
const f3 = makeFrame(f2.tail, 3, p3, 1767100000002, 'ffeeddccbbaa99887766554433221100', 0, 0, 10);
cases.push({
  name: 'frame2_then_stale_frame3',
  frame2: hex(f2.frame),
  staleFrame3: hex(f3.frame),
  expect: 'frame2_commit_stale_quarantined'
});

const out = {
  format: 'gctx-journal-vectors',
  version: 2,
  crc32: 'CRC-32/ISO-HDLC',
  chain: 'sha256(prev || full64Header || payload)',
  commitPayloadHash: 'sha256(u32be(n) || repeat(u64le(seq)||u8(recordType)||u64le(payloadBytes)||payload))',
  productionGenesis: 'SHA256(Guncat.ContextJournal.Genesis.v2 || convId || journalId)',
  frames: cases
};

fs.writeFileSync(__dirname + '/17-journal-vectors.json', JSON.stringify(out, null, 2));
console.log('written', cases.length, 'cases');
