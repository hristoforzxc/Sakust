// A block ends at LF, so UTF-8 scalars, a BOM and CRLF may cross reads.
// Retain the bytes of at most one incomplete line, never a view of the file.
export class TranscriptSearch {
  constructor(api, query, limit = 20n) {
    if (typeof limit !== 'bigint' || limit < 1n || limit > 100n) throw new RangeError('limit must be 1n..100n');
    this.api = api;
    this.query = query;
    this.limit = limit;
    this.tail = new Uint8Array(65536 + 3 + 1); // first-line BOM and a possible CR
    this.used = 0;
    this.lines = 0;
    this.count = 0;
    this.hits = [];
  }

  consume(bytes) {
    const text = this.api.search_block(bytes, this.query, this.limit, BigInt(this.lines));
    const result = JSON.parse(text);
    this.lines = result.lines;
    this.count += result.count;
    if (result.hits.length) this.hits = result.hits.concat(this.hits).slice(0, Number(this.limit));
  }

  write(bytes) {
    if (!this.tail) throw new Error('Search already completed');
    if (!(bytes instanceof Uint8Array)) throw new TypeError('Expected Uint8Array');
    const cut = bytes.lastIndexOf(10) + 1;
    if (cut) {
      if (this.used) {
        const joined = new Uint8Array(this.used + cut);
        joined.set(this.tail.subarray(0, this.used));
        joined.set(bytes.subarray(0, cut), this.used);
        this.consume(joined);
        this.used = 0;
      } else this.consume(bytes.subarray(0, cut));
    }
    const rest = bytes.subarray(cut);
    if (rest.length + this.used > this.tail.length) {
      throw new Error('Строка ' + (this.lines + 1) + ' длиннее 65 536 байт.');
    }
    this.tail.set(rest, this.used);
    this.used += rest.length;
  }

  finish() {
    if (!this.tail) throw new Error('Search already completed');
    if (this.used || !this.lines) this.consume(this.tail.subarray(0, this.used));
    this.tail = null;
    return { lines: this.lines, count: this.count, hits: this.hits };
  }
}
