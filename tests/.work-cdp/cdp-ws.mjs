// CDP over raw WebSocket with continuation-frame support (Tracing.dataCollected
// arrives as huge fragmented frames the previous client dropped).
import net from 'node:net';

export class WS {
  constructor() {
    this.sock = null;
    this.buf = null;
    this.handlers = new Map();
    this.nextId = 1;
    this.assembled = null;
    this.assembledOp = 0;
    this.closed = false;
    this.listeners = null;
  }

  static unmask(payload, mask) {
    const out = Buffer.allocUnsafe(payload.length);
    for (let i = 0; i < payload.length; i++) out[i] = payload[i] ^ mask[i & 3];
    return out;
  }

  connect(port, path = '/devtools/browser') {
    return new Promise((resolve, reject) => {
      const key = Buffer.from('qoder-probe-key-1234567890ab').toString('base64');
      this.sock = net.connect(port, '127.0.0.1', () => {
        const req =
          'GET ' + path + ' HTTP/1.1\r\n' +
          'Host: 127.0.0.1:' + port + '\r\n' +
          'Upgrade: websocket\r\nConnection: Upgrade\r\n' +
          'Sec-WebSocket-Key: ' + key + '\r\nSec-WebSocket-Version: 13\r\n\r\n';
        this.sock.write(req);
      });
      let handshake = Buffer.alloc(0);
      this.buf = Buffer.alloc(0);
      let settled = false;
      this.sock.on('data', (chunk) => {
        if (handshake !== null) {
          handshake = Buffer.concat([handshake, chunk]);
          const idx = handshake.indexOf('\r\n\r\n');
          if (idx === -1) return;
          const rest = handshake.slice(idx + 4);
          handshake = null;
          this.buf = rest;
          this.drain();
          if (!settled) { settled = true; resolve(this); }
          return;
        }
        this.buf = Buffer.concat([this.buf, chunk]);
        this.drain();
      });
      this.sock.on('error', (e) => { if (!settled) { settled = true; reject(e); } });
      this.sock.on('close', () => { this.closed = true; });
    });
  }

  drain() {
    for (;;) {
      const b = this.buf;
      if (b.length < 2) return;
      const fin = (b[0] & 0x80) !== 0;
      const op = b[0] & 0x0f;
      const masked = (b[1] & 0x80) !== 0;
      let len = b[1] & 0x7f;
      let off = 2;
      if (len === 126) { if (b.length < 4) return; len = b.readUInt16BE(2); off = 4; }
      else if (len === 127) { if (b.length < 10) return; len = Number(b.readBigUInt64BE(2)); off = 10; }
      const maskOff = off + (masked ? 4 : 0);
      if (b.length < maskOff + len) return;
      let payload = b.slice(off + (masked ? 4 : 0), off + (masked ? 4 : 0) + len);
      if (masked) payload = WS.unmask(payload, b.slice(off, off + 4));
      this.buf = b.slice(maskOff + len);
      if (op === 9) { this.sendRaw(10, payload); continue; }
      if (op === 8) { this.closed = true; continue; }
      if (op === 0) {
        if (this.assembled) this.assembled = Buffer.concat([this.assembled, payload]);
        if (fin && this.assembled) {
          const done = this.assembled;
          const dop = this.assembledOp;
          this.assembled = null;
          this.dispatch(dop, done);
        }
        continue;
      }
      if (!fin) { this.assembled = Buffer.from(payload); this.assembledOp = op; continue; }
      this.dispatch(op, payload);
    }
  }

  dispatch(op, payload) {
    if (op !== 1) return;
    let msg;
    try { msg = JSON.parse(payload.toString('utf8')); } catch { return; }
    const h = this.handlers.get(msg.id);
    if (h) { this.handlers.delete(msg.id); h(msg); }
    if (this.listeners) {
      try { this.listeners(msg); } catch { /* listener errors must not kill the socket */ }
    }
  }

  send(obj) {
    const id = this.nextId++;
    obj.id = id;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.handlers.delete(id);
        reject(new Error('rpc timeout: ' + (obj.method || 'send')));
      }, 110000);
      this.handlers.set(id, (msg) => { clearTimeout(timer); resolve(msg); });
      this.sendRaw(1, Buffer.from(JSON.stringify(obj), 'utf8'));
    });
  }

  sendRaw(op, payload) {
    WS.k = ((WS.k || 0) + 1) & 255;
    const mask = Buffer.from([WS.k, WS.k ^ 42, 7, WS.k & 200]);
    const masked = WS.unmask(payload, mask);
    let head;
    if (payload.length < 126) head = Buffer.from([0x80 | op, 0x80 | payload.length]);
    else if (payload.length < 65536) {
      head = Buffer.alloc(4);
      head[0] = 0x80 | op; head[1] = 0x80 | 126;
      head.writeUInt16BE(payload.length, 2);
    } else {
      head = Buffer.alloc(10);
      head[0] = 0x80 | op; head[1] = 0x80 | 127;
      head.writeBigUInt64BE(BigInt(payload.length), 2);
    }
    this.sock.write(Buffer.concat([head, mask, masked]));
  }

  onMessage(fn) { this.listeners = fn; }
}

export async function listTargets(port) {
  const res = await fetch('http://127.0.0.1:' + port + '/json/list');
  return res.json();
}
