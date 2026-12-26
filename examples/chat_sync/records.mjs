// Four little-endian U32 fields per event, without a per-record byte buffer.
export function encodeEvents(rows) {
  const data = new Uint8Array(rows.length * 16);
  const view = new DataView(data.buffer);
  for (const [i, fields] of rows.entries()) {
    if (fields.length !== 4) throw new TypeError('Expected four fields');
    for (const [j, field] of fields.entries()) {
      if (!Number.isInteger(field) || field < 0 || field > 0xffffffff) throw new RangeError('Expected U32');
      view.setUint32(16 * i + 4 * j, field, true);
    }
  }
  return data;
}
