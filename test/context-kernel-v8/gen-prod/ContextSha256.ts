// ContextSha256: synchronous pure-TS SHA-256 with built-in UTF-8 encoding for deterministic kernel hashes.
// No platform imports (ArkTS-safe); validated against node:crypto in test/context-kernel-v8.
import { HashProvider } from './ContextTypes.ts';

const SHA256_K: number[] = [
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
];

export class ContextSha256 {
  static utf8Bytes(text: string): Uint8Array {
    const out: number[] = [];
    for (let i: number = 0; i < text.length; i++) {
      let cp: number = text.charCodeAt(i);
      if (cp >= 0xd800 && cp <= 0xdbff && i + 1 < text.length) {
        const next: number = text.charCodeAt(i + 1);
        if (next >= 0xdc00 && next <= 0xdfff) {
          cp = 0x10000 + ((cp - 0xd800) << 10) + (next - 0xdc00);
          i++;
        }
      }
      if (cp < 0x80) {
        out.push(cp);
      } else if (cp < 0x800) {
        out.push(0xc0 | (cp >> 6), 0x80 | (cp & 0x3f));
      } else if (cp < 0x10000) {
        out.push(0xe0 | (cp >> 12), 0x80 | ((cp >> 6) & 0x3f), 0x80 | (cp & 0x3f));
      } else {
        out.push(0xf0 | (cp >> 18), 0x80 | ((cp >> 12) & 0x3f), 0x80 | ((cp >> 6) & 0x3f), 0x80 | (cp & 0x3f));
      }
    }
    return new Uint8Array(out);
  }

  static hexOfBytes(bytes: Uint8Array): string {
    const len: number = bytes.length;
    const bitLenHi: number = Math.floor((len * 8) / 4294967296);
    const bitLenLo: number = (len * 8) >>> 0;
    const paddedLen: number = ((len + 8) >> 6 << 6) + 64;
    const msg: Uint8Array = new Uint8Array(paddedLen);
    msg.set(bytes, 0);
    msg[len] = 0x80;
    msg[paddedLen - 8] = (bitLenHi >>> 24) & 0xff;
    msg[paddedLen - 7] = (bitLenHi >>> 16) & 0xff;
    msg[paddedLen - 6] = (bitLenHi >>> 8) & 0xff;
    msg[paddedLen - 5] = bitLenHi & 0xff;
    msg[paddedLen - 4] = (bitLenLo >>> 24) & 0xff;
    msg[paddedLen - 3] = (bitLenLo >>> 16) & 0xff;
    msg[paddedLen - 2] = (bitLenLo >>> 8) & 0xff;
    msg[paddedLen - 1] = bitLenLo & 0xff;

    let h0: number = 0x6a09e667;
    let h1: number = 0xbb67ae85;
    let h2: number = 0x3c6ef372;
    let h3: number = 0xa54ff53a;
    let h4: number = 0x510e527f;
    let h5: number = 0x9b05688c;
    let h6: number = 0x1f83d9ab;
    let h7: number = 0x5be0cd19;
    const w: number[] = new Array<number>(64);

    for (let off: number = 0; off < paddedLen; off += 64) {
      for (let i: number = 0; i < 16; i++) {
        const j: number = off + i * 4;
        w[i] = ((msg[j] << 24) | (msg[j + 1] << 16) | (msg[j + 2] << 8) | msg[j + 3]) | 0;
      }
      for (let i: number = 16; i < 64; i++) {
        const x: number = w[i - 15];
        const y: number = w[i - 2];
        const s0: number = ((x >>> 7) | (x << 25)) ^ ((x >>> 18) | (x << 14)) ^ (x >>> 3);
        const s1: number = ((y >>> 17) | (y << 15)) ^ ((y >>> 19) | (y << 13)) ^ (y >>> 10);
        w[i] = (w[i - 16] + s0 + w[i - 7] + s1) | 0;
      }
      let a: number = h0;
      let b: number = h1;
      let c: number = h2;
      let d: number = h3;
      let e: number = h4;
      let f: number = h5;
      let g: number = h6;
      let h: number = h7;
      for (let i: number = 0; i < 64; i++) {
        const S1: number = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7));
        const ch: number = (e & f) ^ (~e & g);
        const temp1: number = (h + S1 + ch + SHA256_K[i] + w[i]) | 0;
        const S0: number = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10));
        const maj: number = (a & b) ^ (a & c) ^ (b & c);
        const temp2: number = (S0 + maj) | 0;
        h = g;
        g = f;
        f = e;
        e = (d + temp1) | 0;
        d = c;
        c = b;
        b = a;
        a = (temp1 + temp2) | 0;
      }
      h0 = (h0 + a) | 0;
      h1 = (h1 + b) | 0;
      h2 = (h2 + c) | 0;
      h3 = (h3 + d) | 0;
      h4 = (h4 + e) | 0;
      h5 = (h5 + f) | 0;
      h6 = (h6 + g) | 0;
      h7 = (h7 + h) | 0;
    }

    const parts: number[] = [h0, h1, h2, h3, h4, h5, h6, h7];
    let out: string = '';
    for (let i: number = 0; i < parts.length; i++) {
      const hex: string = (parts[i] >>> 0).toString(16);
      out += '00000000'.substring(hex.length) + hex;
    }
    return out;
  }

  static hexOfUtf8(text: string): string {
    return ContextSha256.hexOfBytes(ContextSha256.utf8Bytes(text));
  }
}

export class Sha256HashProvider extends HashProvider {
  sha256Hex(text: string): string {
    return ContextSha256.hexOfUtf8(text);
  }
}
