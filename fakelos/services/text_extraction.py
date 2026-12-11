"""Text extraction from uploaded files using only the standard library.

PDF is the format applicants actually upload, so it gets a small purpose
built reader: streams are inflated, objects packed in object streams are
unpacked, and every text-showing operator is decoded through the
``ToUnicode`` table of the font that is active at that point. This is
what makes Greek text from Word, LibreOffice, browsers and LaTeX readable
without a third-party PDF library.

Scanned documents contain no text layer; they are reported as unreadable
and left for a person to check (see ``extract_text``).
"""
from __future__ import annotations

import base64
import os
import re
import zipfile
import zlib
from dataclasses import dataclass, field

MIN_TEXT_CHARS = 30


@dataclass
class CMap:
    """A font's code -> text table and the byte width of its codes."""
    table: dict[int, str] = field(default_factory=dict)
    width: int = 2


# --- low-level PDF parsing ---------------------------------------------
_OBJ_RE = re.compile(rb"(\d+)\s+0\s+obj\b(.*?)\bendobj", re.S)
_STREAM_RE = re.compile(rb"stream\r?\n(.*?)\r?\n?endstream", re.S)


def _inflate(data: bytes) -> bytes | None:
    try:
        return zlib.decompress(data)
    except zlib.error:
        try:                      # tolerate a truncated or padded stream
            return zlib.decompressobj().decompress(data)
        except zlib.error:
            return None


def _pdf_objects(raw: bytes) -> dict[int, tuple[bytes, bytes | None]]:
    """Return ``{object number: (dictionary bytes, decoded stream or None)}``."""
    objects: dict[int, tuple[bytes, bytes | None]] = {}
    for match in _OBJ_RE.finditer(raw):
        number, body = int(match.group(1)), match.group(2)
        stream = _STREAM_RE.search(body)
        data = None
        if stream:
            data = stream.group(1)
            header = body[:stream.start()]
            if b"ASCII85Decode" in header:
                try:
                    data = base64.a85decode(data.strip(), adobe=data.strip().startswith(b"<~"))
                except ValueError:
                    try:
                        data = base64.a85decode(data.strip().removesuffix(b"~>"))
                    except ValueError:
                        pass
            if b"FlateDecode" in header:
                data = _inflate(data) or data
        objects[number] = (body, data)

    # PDF 1.5+ may pack dictionaries (fonts, resources) inside object streams
    for body, data in list(objects.values()):
        if data is None or b"/ObjStm" not in body:
            continue
        count = re.search(rb"/N\s+(\d+)", body)
        first = re.search(rb"/First\s+(\d+)", body)
        if not count or not first:
            continue
        offset_table = data[:int(first.group(1))].split()
        payload = data[int(first.group(1)):]
        pairs = [(int(offset_table[i]), int(offset_table[i + 1]))
                 for i in range(0, min(len(offset_table) - 1, 2 * int(count.group(1))), 2)]
        for index, (number, start) in enumerate(pairs):
            end = pairs[index + 1][1] if index + 1 < len(pairs) else len(payload)
            objects.setdefault(number, (payload[start:end], None))
    return objects


def _hex_to_text(hex_bytes: bytes) -> str:
    digits = hex_bytes.decode("ascii", errors="ignore")
    if len(digits) % 2:
        digits += "0"
    try:
        return bytes.fromhex(digits).decode("utf-16-be", errors="ignore")
    except ValueError:
        return ""


def _parse_cmap(data: bytes | None) -> CMap:
    """Read a ``ToUnicode`` CMap (``bfchar`` and ``bfrange`` sections)."""
    cmap = CMap()
    if not data:
        return cmap
    space = re.search(rb"begincodespacerange\s*<([0-9A-Fa-f]+)>", data)
    if space:
        cmap.width = max(1, len(space.group(1)) // 2)
    for block in re.finditer(rb"beginbfchar(.*?)endbfchar", data, re.S):
        for pair in re.finditer(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block.group(1)):
            cmap.table[int(pair.group(1), 16)] = _hex_to_text(pair.group(2))
    for block in re.finditer(rb"beginbfrange(.*?)endbfrange", data, re.S):
        body = block.group(1)
        for rng in re.finditer(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", body):
            low, high = int(rng.group(1), 16), int(rng.group(2), 16)
            base = _hex_to_text(rng.group(3))
            if not base:
                continue
            for i in range(min(high - low + 1, 65536)):
                try:
                    cmap.table[low + i] = base[:-1] + chr(ord(base[-1]) + i)
                except ValueError:
                    break
        for rng in re.finditer(rb"<([0-9A-Fa-f]+)>\s*<[0-9A-Fa-f]+>\s*\[(.*?)\]", body, re.S):
            low = int(rng.group(1), 16)
            for i, item in enumerate(re.finditer(rb"<([0-9A-Fa-f]+)>", rng.group(2))):
                cmap.table[low + i] = _hex_to_text(item.group(1))
    return cmap


@dataclass
class Font:
    """What is needed to read and place text set in one font."""
    cmap: CMap = field(default_factory=CMap)
    widths: dict[int, float] = field(default_factory=dict)
    default_width: float | None = None

    def advance(self, codes: bytes, size: float) -> float | None:
        """Horizontal advance of ``codes`` in text-space units, if known."""
        if not self.widths and self.default_width is None:
            return None
        step = self.cmap.width
        total = 0.0
        for i in range(0, len(codes) - step + 1, step):
            code = int.from_bytes(codes[i:i + step], "big")
            total += self.widths.get(code, self.default_width or 500.0)
        return total / 1000.0 * size


_NUMBER = rb"-?\d*\.?\d+"


def _resolve(objects, body: bytes, key: bytes) -> bytes | None:
    """Value of an array entry ``key`` given inline or as an indirect reference."""
    inline = re.search(key + rb"\s*\[", body)
    if inline:
        depth, start = 0, inline.end() - 1
        for position in range(start, len(body)):
            if body[position:position + 1] == b"[":
                depth += 1
            elif body[position:position + 1] == b"]":
                depth -= 1
                if depth == 0:
                    return body[start + 1:position]
        return None
    ref = re.search(key + rb"\s+(\d+)\s+0\s+R", body)
    if ref and int(ref.group(1)) in objects:
        target = objects[int(ref.group(1))][0].strip()
        return target[1:-1] if target.startswith(b"[") and target.endswith(b"]") else target
    return None


def _simple_widths(objects, body: bytes) -> dict[int, float]:
    first = re.search(rb"/FirstChar\s+(\d+)", body)
    array = _resolve(objects, body, rb"/Widths")
    if not first or array is None:
        return {}
    return {int(first.group(1)) + i: float(w)
            for i, w in enumerate(re.findall(_NUMBER, array))}


def _cid_widths(objects, body: bytes) -> tuple[dict[int, float], float]:
    """Parse the ``/W`` array of a CID font: ``c [w ...]`` and ``c1 c2 w`` runs."""
    default = re.search(rb"/DW\s+(" + _NUMBER + rb")", body)
    widths: dict[int, float] = {}
    array = _resolve(objects, body, rb"/W")
    if array is not None:
        tokens = re.findall(rb"\[|\]|" + _NUMBER, array)
        i = 0
        while i < len(tokens):
            if tokens[i] in (b"[", b"]"):
                i += 1
                continue
            start = int(float(tokens[i]))
            if i + 1 < len(tokens) and tokens[i + 1] == b"[":
                i += 2
                while i < len(tokens) and tokens[i] != b"]":
                    widths[start] = float(tokens[i])
                    start += 1
                    i += 1
                i += 1
            elif i + 2 < len(tokens):
                end, width = int(float(tokens[i + 1])), float(tokens[i + 2])
                for code in range(start, min(end, start + 65535) + 1):
                    widths[code] = width
                i += 3
            else:
                break
    return widths, float(default.group(1)) if default else 1000.0


def _fonts(objects) -> tuple[dict[str, Font], Font]:
    """Map each font resource name (``F1``) to its own decoding table and
    glyph widths.

    Glyph codes are only meaningful per font, so a document with a regular
    and a bold face needs two different tables. A merged table is returned
    as fallback for content whose font cannot be resolved.
    """
    by_object: dict[int, Font] = {}
    for number, (body, _) in objects.items():
        if b"/Font" not in body or b"/FontDescriptor" in body and b"/Subtype" not in body:
            continue
        font = Font()
        ref = re.search(rb"/ToUnicode\s+(\d+)\s+0\s+R", body)
        if ref and int(ref.group(1)) in objects:
            font.cmap = _parse_cmap(objects[int(ref.group(1))][1])
        child = re.search(rb"/DescendantFonts\s*\[\s*(\d+)\s+0\s+R", body)
        if child and int(child.group(1)) in objects:
            font.widths, font.default_width = _cid_widths(objects, objects[int(child.group(1))][0])
            if font.cmap.table:
                font.cmap.width = 2
        else:
            font.widths = _simple_widths(objects, body)
        if font.cmap.table or font.widths:
            by_object[number] = font

    by_name: dict[str, Font] = {}

    def register(dictionary: bytes) -> None:
        for ref in re.finditer(rb"/([A-Za-z0-9_.+-]+)\s+(\d+)\s+0\s+R", dictionary):
            if int(ref.group(2)) in by_object:
                by_name[ref.group(1).decode("latin-1")] = by_object[int(ref.group(2))]

    for body, _ in objects.values():
        for inline in re.finditer(rb"/Font\s*<<(.*?)>>", body, re.S):
            register(inline.group(1))
        for ref in re.finditer(rb"/Font\s+(\d+)\s+0\s+R", body):
            if int(ref.group(1)) in objects:
                register(objects[int(ref.group(1))][0])

    merged = Font()
    for font in by_object.values():
        merged.cmap.table.update(font.cmap.table)
        merged.cmap.width = font.cmap.width
    return by_name, merged


_ESCAPES = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f",
            b"(": b"(", b")": b")", b"\\": b"\\"}


def _unescape(literal: bytes) -> bytes:
    """Resolve the escape sequences of a PDF literal string."""
    def replace(match: re.Match) -> bytes:
        token = match.group(1)
        if token[:1].isdigit():
            return bytes([int(token, 8) & 0xFF])
        return _ESCAPES.get(token, token)
    return re.sub(rb"\\([0-7]{1,3}|.)", replace, literal, flags=re.S)


def _decode(codes: bytes, cmap: CMap) -> str:
    if cmap.table:
        step = cmap.width
        values = [int.from_bytes(codes[i:i + step], "big") for i in range(0, len(codes) - step + 1, step)]
        if values and sum(1 for v in values if v in cmap.table) >= len(values) * 0.5:
            return "".join(cmap.table.get(v, "") for v in values)
    return codes.decode("latin-1", errors="ignore")


@dataclass
class _Fragment:
    x: float
    y: float
    end: float | None       # None when the font's widths are unknown
    size: float
    text: str


_TOKEN_RE = re.compile(
    rb"/([A-Za-z0-9_.+-]+)\s+(" + _NUMBER + rb")\s+Tf"                    # 1,2: font, size
    rb"|\(((?:\\.|[^()\\])*)\)\s*(Tj|'|\")"                               # 3,4: (text) Tj
    rb"|\[((?:\\.|[^\]\\])*)\]\s*TJ"                                       # 5: [ ... ] TJ
    rb"|<([0-9A-Fa-f\s]+)>\s*Tj"                                           # 6: <hex> Tj
    rb"|(" + _NUMBER + rb")\s+(" + _NUMBER + rb")\s+T[dD]"                 # 7,8: relative move
    rb"|(" + _NUMBER + rb")\s+" + _NUMBER + rb"\s+" + _NUMBER + rb"\s+("   # 9: a
    + _NUMBER + rb")\s+(" + _NUMBER + rb")\s+(" + _NUMBER + rb")\s+Tm"     # 10,11,12: d, e, f
    rb"|(T\*)|(BT)",                                                       # 13, 14
    re.S)
_ARRAY_ITEM_RE = re.compile(rb"\(((?:\\.|[^()\\])*)\)|<([0-9A-Fa-f\s]+)>|(" + _NUMBER + rb")")


def _fragments(stream: bytes, fonts: dict[str, Font], fallback: Font) -> list[_Fragment]:
    """Walk a content stream and return every shown string with its position.

    Only the part of the text state that matters for reading order is
    tracked: the start of the current line, the horizontal cursor, the
    font and its size.
    """
    out: list[_Fragment] = []
    font, size = fallback, 12.0
    scale_x = scale_y = 1.0
    line_x = line_y = x = 0.0

    def show(codes: bytes) -> None:
        nonlocal x
        text = _decode(codes, font.cmap)
        advance = font.advance(codes, size)
        end = x + advance * scale_x if advance is not None else None
        if text:
            out.append(_Fragment(x, line_y, end, size * abs(scale_y or 1.0), text))
        if end is not None:
            x = end

    def from_hex(raw: bytes) -> bytes:
        try:
            return bytes.fromhex(re.sub(rb"\s", b"", raw).decode("ascii"))
        except ValueError:
            return b""

    for token in _TOKEN_RE.finditer(stream):
        if token.group(1):
            font = fonts.get(token.group(1).decode("latin-1"), fallback)
            size = float(token.group(2)) or 12.0
        elif token.group(3) is not None:
            if token.group(4) != b"Tj":                    # ' and " start a new line first
                line_y -= size * 1.2 * scale_y
                x = line_x
            show(_unescape(token.group(3)))
        elif token.group(5) is not None:
            for item in _ARRAY_ITEM_RE.finditer(token.group(5)):
                if item.group(1) is not None:
                    show(_unescape(item.group(1)))
                elif item.group(2) is not None:
                    show(from_hex(item.group(2)))
                else:
                    shift = float(item.group(3)) / 1000.0 * size * scale_x
                    x -= shift
                    if font.advance(b"", size) is None and float(item.group(3)) < -180 and out:
                        out[-1].text += " "             # widths unknown: a wide gap is a space
        elif token.group(6) is not None:
            show(from_hex(token.group(6)))
        elif token.group(7) is not None:
            line_x += float(token.group(7)) * scale_x
            line_y += float(token.group(8)) * scale_y
            x = line_x
        elif token.group(9) is not None:
            scale_x = float(token.group(9)) or 1.0
            scale_y = float(token.group(10)) or 1.0
            line_x, line_y = float(token.group(11)), float(token.group(12))
            x = line_x
        elif token.group(13):
            line_y -= size * 1.2 * scale_y
            x = line_x
        else:                                              # BT resets the text matrix
            scale_x = scale_y = 1.0
            line_x = line_y = x = 0.0
    return out


def _page_text(stream: bytes, fonts: dict[str, Font], fallback: Font) -> str:
    """Assemble the fragments of one content stream into lines of text.

    Consecutive fragments on the same baseline form a line and are ordered
    from left to right: generators such as LibreOffice draw the characters
    of a fallback font in a separate pass, so stream order alone is not
    reading order. A horizontal gap between fragments becomes a space.
    """
    lines: list[list[_Fragment]] = []
    for fragment in _fragments(stream, fonts, fallback):
        if lines and abs(lines[-1][0].y - fragment.y) <= 0.3 * max(fragment.size, 1.0):
            lines[-1].append(fragment)
        else:
            lines.append([fragment])

    rendered = []
    for line in lines:
        positioned = all(fragment.end is not None for fragment in line)
        if positioned:
            line = sorted(line, key=lambda fragment: fragment.x)
        text, previous = "", None
        for fragment in line:
            if previous is not None and positioned:
                gap = fragment.x - previous.end
                if gap > 0.15 * fragment.size and not text.endswith(" ") and not fragment.text.startswith(" "):
                    text += " "
            text += fragment.text
            previous = fragment
        rendered.append(text)
    return "\n".join(rendered)


def extract_text_from_pdf(path: str) -> str:
    """Return the text layer of a PDF, or ``""`` when there is none."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
    except OSError:
        return ""

    objects = _pdf_objects(raw)
    fonts, fallback = _fonts(objects)
    pages = []
    for _, data in objects.values():
        if not data or (b"Tj" not in data and b"TJ" not in data):
            continue
        if b"beginbfchar" in data or b"beginbfrange" in data:
            continue                                    # a CMap, not page content
        pages.append(_page_text(data, fonts, fallback))

    text = "\n".join(pages)
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def is_encrypted_pdf(path: str) -> bool:
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
    except OSError:
        return False
    return re.search(rb"/Encrypt\s+\d+\s+0\s+R", raw[-4096:]) is not None or b"/Encrypt" in raw[-2048:]


def extract_text_from_docx(path: str) -> str:
    """A .docx is a ZIP archive; the body lives in ``word/document.xml``."""
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("word/document.xml").decode("utf-8", errors="ignore")
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<w:tab/>|<w:br/>", " ", xml)
    text = re.sub(r"<[^>]+>", "", xml)
    text = (text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
                .replace("&quot;", '"').replace("&apos;", "'"))
    return re.sub(r"[ \t]+", " ", text).strip()


def extract_text(path: str, filename: str) -> tuple[str, str | None]:
    """Return ``(text, problem)``.

    ``problem`` is a message for the reader when no usable text could be
    obtained (missing file, scan without text layer, image, locked PDF).
    """
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if not os.path.exists(path):
        return "", "Το αρχείο δεν βρέθηκε στον διακομιστή."
    if extension == "pdf":
        text = extract_text_from_pdf(path)
        if len(text) < MIN_TEXT_CHARS:
            if is_encrypted_pdf(path):
                return "", "Το PDF είναι κλειδωμένο και δεν μπορεί να διαβαστεί αυτόματα."
            return "", ("Δεν βρέθηκε κείμενο στο αρχείο (πιθανόν σαρωμένο έγγραφο). "
                        "Θα ελεγχθεί από τη γραμματεία.")
        return text, None
    if extension == "docx":
        try:
            text = extract_text_from_docx(path)
        except (zipfile.BadZipFile, KeyError, OSError):
            return "", "Το αρχείο Word δεν μπόρεσε να διαβαστεί."
        if len(text) < MIN_TEXT_CHARS:
            return "", "Το αρχείο Word δεν περιέχει αρκετό κείμενο για έλεγχο."
        return text, None
    if extension in {"jpg", "jpeg", "png"}:
        return "", "Το αρχείο είναι εικόνα· το περιεχόμενό του θα ελεγχθεί από τη γραμματεία."
    return "", f"Ο τύπος αρχείου .{extension} δεν υποστηρίζεται."
