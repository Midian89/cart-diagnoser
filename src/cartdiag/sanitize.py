"""Central sanitization for binary-derived text (Round 2, item 4).

ONE policy for every text surface that renders text derived from
dump bytes (ROM headers, strings, metadata): the plain-text report,
the probe sheet, case summaries/exports, identification titles, and
the GUI display layer (which previously had its own lossy
``gui.tk_safe`` that rendered every control character as '.').

Policy
------
- Input may be ``bytes``/``bytearray`` (decoded byte-exactly: each
  byte maps independently, so no decoding error can occur and no
  byte can be silently dropped) or ``str`` (already-decoded text,
  e.g. engine header fields, which the engine decoded with
  ``errors="replace"`` and NUL-stripping at the edges only).
- Printable characters are preserved verbatim, with ONE exception:
  the backslash is doubled (``\\``). That keeps the mapping
  injective: without it, a raw ESC byte and the four printable
  characters ``\\x1B`` would render identically.
- Every non-printable character renders in escaped form ``\\xNN``
  (uppercase hex, exactly two digits for code points <= 0xFF):
  all C0 controls (0x00-0x1F, including NUL, TAB, CR, LF), DEL
  (0x7F) and the C1 range (0x80-0x9F). Code points above 0xFF that
  are not printable (surrogates, unassigned format characters are
  left to ``str.isprintable``) render as ``\\uNNNN``.
- Nothing is ever truncated: an embedded NUL renders as ``\\x00``
  and the text after it survives (the Round 1 GUI bug was Tcl
  strings ending at the first NUL).
- The mapping is injective: distinct inputs render distinctly.
  ``sanitize_text(b"\\x1b") == "\\\\x1B"`` as four visible
  characters, while the printable look-alike ``"\\\\x1B"`` (a
  literal backslash followed by ``x1B``) renders with its backslash
  doubled, so the two never collide.

Raw access is NOT removed: :func:`hex_dump` renders an exact
offset/hex/ASCII view of the underlying bytes, and callers that hold
the raw bytes keep them (stored evidence, case packages and the
engine itself are untouched by this module -- sanitization happens
at render/display time only).
"""

__all__ = ["sanitize_text", "sanitize_bytes", "sanitize_value",
           "hex_dump", "contains_raw_controls"]


def _escape_char(ch):
    """Render one character under the module policy."""
    if ch == "\\":
        return "\\\\"
    code = ord(ch)
    if 0x20 <= code <= 0x7E:
        return ch
    if code <= 0xFF:
        return "\\x%02X" % code
    if ch.isprintable():
        return ch
    return "\\u%04X" % code


def sanitize_bytes(data):
    """Sanitize raw bytes, byte-exactly.

    Each byte maps independently: printable ASCII (0x20-0x7E) as
    itself (backslash doubled), every other byte as ``\\xNN``. No
    decoding is attempted, so invalid UTF-8, embedded NULs and
    arbitrary binary all render completely and unambiguously.
    """
    if isinstance(data, (bytearray, memoryview)):
        data = bytes(data)
    if not isinstance(data, bytes):
        raise TypeError("sanitize_bytes expects bytes, got %s"
                        % type(data).__name__)
    out = []
    for byte in data:
        if byte == 0x5C:  # backslash
            out.append("\\\\")
        elif 0x20 <= byte <= 0x7E:
            out.append(chr(byte))
        else:
            out.append("\\x%02X" % byte)
    return "".join(out)


def sanitize_text(value):
    """Sanitize binary-derived text for any display/report surface.

    Accepts ``bytes``/``bytearray`` (byte-exact path, see
    :func:`sanitize_bytes`) or ``str``. ``None`` passes through as
    ``None`` so optional fields stay optional. This is THE function
    surfaces should call -- including the GUI display layer (it is a
    drop-in, lossless replacement for ``gui.tk_safe``: text survives
    whole, with control characters shown escaped instead of '.').
    """
    if value is None:
        return None
    if isinstance(value, (bytes, bytearray, memoryview)):
        return sanitize_bytes(value)
    if not isinstance(value, str):
        value = str(value)
    return "".join(_escape_char(ch) for ch in value)


def sanitize_value(value):
    """Recursively sanitize every string/bytes leaf of a JSON-able
    structure (dicts, lists, tuples). Keys are sanitized too. Raw
    evidence structures must NOT be passed through this before
    storage -- it is for display copies (case summaries, exports
    meant for reading) only."""
    if isinstance(value, dict):
        return {sanitize_text(k) if isinstance(k, (str, bytes)) else k:
                sanitize_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [sanitize_value(v) for v in value]
    if isinstance(value, (str, bytes, bytearray)):
        return sanitize_text(value)
    return value


def contains_raw_controls(text):
    """True when a rendered string still carries a raw control
    character (C0, DEL or C1) -- the audit predicate the injection
    tests use on every report surface."""
    if not isinstance(text, str):
        return False
    return any(ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F
               for ch in text)


def hex_dump(data, base=0, width=16):
    """The raw view helper: a classic offset / hex / ASCII dump.

    The ASCII column uses '.' for non-printable bytes (that column
    is a visual aid only; the hex column is exact), so the dump as
    a whole is an unambiguous rendering of the raw bytes.
    """
    if isinstance(data, (bytearray, memoryview)):
        data = bytes(data)
    lines = []
    for off in range(0, len(data), width):
        chunk = data[off:off + width]
        hexpart = " ".join("%02X" % b for b in chunk)
        asciipart = "".join(
            chr(b) if 0x20 <= b <= 0x7E else "." for b in chunk)
        lines.append("%08X  %-47s  |%s|" % (base + off, hexpart,
                                            asciipart))
    return "\n".join(lines) + ("\n" if lines else "")
