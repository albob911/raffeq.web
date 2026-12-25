import hashlib
import hmac
import io
import json
import re
import warnings
from urllib.parse import parse_qsl

from flask import abort
from PIL import Image
from pypdf import PdfReader


def telegram(raw, token, now):
    try:
        pairs = parse_qsl(raw, strict_parsing=True, max_num_fields=24)
        data = dict(pairs)
        if len(pairs) != len(data):
            abort(401)
        supplied = data.pop("hash")
        message = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
        key = hmac.digest(b"WebAppData", token.encode(), "sha256")
        expected = hmac.digest(key, message.encode(), "sha256").hex()
        if not hmac.compare_digest(expected, supplied):
            abort(401)
        if not 0 <= now - int(data["auth_date"]) <= 300:
            abort(401)
        uid = json.loads(data["user"])["id"]
        if type(uid) is not int or not 0 < uid < 2**63:
            abort(401)
        return uid, expected
    except (KeyError, ValueError, TypeError, RecursionError):
        abort(401)


def receipt(file):
    if not file:
        abort(400)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(file.stream, formats=["PNG", "JPEG"]) as picture:
                if picture.width * picture.height > 12000000:
                    abort(413)
                picture.thumbnail((2200, 2200))
                out = io.BytesIO()
                picture.convert("RGB").save(out, "JPEG", quality=92)
    except (OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        abort(400)
    content = out.getvalue()
    return content, hashlib.sha256(content).hexdigest()


def document(file):
    if not file:
        abort(400)
    data = file.read()
    if not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF"):
        abort(400)
    if re.search(rb"/(JS|JavaScript|OpenAction|AA|Launch|EmbeddedFile|RichMedia|XFA)\b", data):
        abort(400)
    try:
        pdf = PdfReader(io.BytesIO(data), strict=True)
        valid = not pdf.is_encrypted and 0 < len(pdf.pages) <= 150
    except Exception:
        abort(400)
    if not valid:
        abort(400)
    return data
