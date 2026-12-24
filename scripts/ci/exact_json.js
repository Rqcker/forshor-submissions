'use strict';
// JSON read and write with integers kept exact, on any Node.js. A verification record (a tree's printed bands carry points of 2^230 and
// more) is read here, given a handle and a receipt, and written back for the Python publisher, which hashes it. JSON.parse turns an
// integer above 2^53 into a double and JSON.stringify writes that double back as "1.725436586697641e+69", so the record no longer
// matched its own digest and the publisher refused it. parseExact reads such an integer as a marker string holding its digits and
// stringifyExact writes the digits back as a number. The same holds for a number with a fraction or exponent that JSON.stringify would
// spell differently: Python writes an integral float as "97740583.0", JavaScript writes it back as "97740583", and the Python publisher's
// canonical JSON (and so a ForShor-Rust record's seal) differs. Such a number is read as a marker holding its exact text and written back
// verbatim. Every other value is JSON's own.
const MARK = '\u{1F522}exact-int:';          // a marker no record carries; never reaches the file
const NUMBER = /-?\d+(\.\d+)?([eE][+-]?\d+)?/y;

function mark(text) {
  let out = '', i = 0;
  while (i < text.length) {
    const c = text[i];
    if (c === '"') {                          // copy a string through, honouring escapes
      let j = i + 1;
      while (j < text.length && text[j] !== '"') j += text[j] === '\\' ? 2 : 1;
      out += text.slice(i, j + 1); i = j + 1;
    } else if (c === '-' || (c >= '0' && c <= '9')) {
      NUMBER.lastIndex = i;
      const m = NUMBER.exec(text);
      const token = m ? m[0] : c;
      const integer = m && m[1] === undefined && m[2] === undefined;
      const exact = integer ? Number.isSafeInteger(Number(token)) : !m || JSON.stringify(Number(token)) === token;
      out += exact ? token : `"${MARK}${token}"`;
      i += token.length;
    } else { out += c; i += 1; }
  }
  return out;
}

const parseExact = text => JSON.parse(mark(text));
const stringifyExact = value => JSON.stringify(value).replace(new RegExp(`"${MARK}(-?\\d+(?:\\.\\d+)?(?:[eE][+-]?\\d+)?)"`, 'gu'), '$1');

module.exports = { parseExact, stringifyExact };
