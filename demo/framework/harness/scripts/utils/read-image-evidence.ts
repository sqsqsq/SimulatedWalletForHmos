import * as fs from 'fs';

export type ImageInputMode = 'none' | 'tool_read' | 'native_attach';

export interface ImageDims {
  /** 像素宽（无法解析则 null） */
  w: number | null;
  /** 像素高（无法解析则 null） */
  h: number | null;
  /** 文件字节数 */
  bytes: number;
  /** 'png' | 'jpeg' | null（未识别格式） */
  format: 'png' | 'jpeg' | null;
}

const PNG_SIGNATURE = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);

/** Read PNG/JPEG dimensions without loading a decoder. */
export function readImageDimensions(absPath: string): ImageDims | null {
  if (!fs.existsSync(absPath)) return null;
  let bytes: number;
  let buf: Buffer;
  try {
    bytes = fs.statSync(absPath).size;
    const fd = fs.openSync(absPath, 'r');
    try {
      const cap = Math.min(bytes, 65536);
      buf = Buffer.alloc(cap);
      fs.readSync(fd, buf, 0, cap, 0);
    } finally {
      fs.closeSync(fd);
    }
  } catch {
    return null;
  }
  // PNG
  if (
    buf.length >= 24 && buf.subarray(0, 8).equals(PNG_SIGNATURE) && buf.toString('ascii', 12, 16) === 'IHDR'
  ) {
    return { w: buf.readUInt32BE(16), h: buf.readUInt32BE(20), bytes, format: 'png' };
  }
  // JPEG
  if (buf.length >= 4 && buf[0] === 0xff && buf[1] === 0xd8) {
    let off = 2;
    while (off + 9 < buf.length) {
      if (buf[off] !== 0xff) {
        off++;
        continue;
      }
      const marker = buf[off + 1];
      if (marker >= 0xc0 && marker <= 0xcf && marker !== 0xc4 && marker !== 0xc8 && marker !== 0xcc) {
        return { w: buf.readUInt16BE(off + 7), h: buf.readUInt16BE(off + 5), bytes, format: 'jpeg' };
      }
      const segLen = buf.readUInt16BE(off + 2);
      if (segLen < 2) break;
      off += 2 + segLen;
    }
    return { w: null, h: null, bytes, format: 'jpeg' };
  }
  return { w: null, h: null, bytes, format: null };
}
