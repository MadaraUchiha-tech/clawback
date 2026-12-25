"""Checks a running Clawback from outside: python3 deploy/smoke.py https://example.com

Opens a demo, adds a photo of an invoice and waits until it has been read. Needs DEMO=1 and nothing but Python. Without a
photo of your own, it uses one that the demo already has, and checks that this is noticed.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path
from typing import Any
from uuid import uuid4


SAMPLE = Path(__file__).parent.parent / "api/src/clawback/samples/hv-208841.jpg"


def main(site: str, photo: Path) -> None:
    cookies = CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookies))

    def call(method: str, path: str, body: bytes | None = None, kind: str = "application/json") -> Any:
        request = urllib.request.Request(site + path, body, {"Origin": site, "Content-Type": kind}, method=method)  # noqa: S310
        with opener.open(request, timeout=60) as answer:
            content = answer.read()
            return json.loads(content) if content else None

    assert call("GET", "/api/health")["ok"]
    call("POST", "/api/demo", b"")
    border = uuid4().hex
    head = f'--{border}\r\nContent-Disposition: form-data; name="file"; filename="invoice.jpg"\r\n'
    content = photo.read_bytes() + b"smoke"  # a few bytes behind the picture make it a new file
    body = f"{head}Content-Type: image/jpeg\r\n\r\n".encode() + content + f"\r\n--{border}--\r\n".encode()
    document = call("POST", "/api/documents", body, f"multipart/form-data; boundary={border}")["document"]
    start = time.monotonic()
    while document["status"] in ("waiting", "running") and time.monotonic() - start < 120:
        time.sleep(1)
        document = call("POST", f"/api/documents/{document['id']}/read", b"")
    print(f"{document['status']} ({document['invoice_status']}) after {time.monotonic() - start:.0f} s")
    expected = {"copy"} if photo == SAMPLE else {"checked", "review", "copy"}
    assert document["status"] == "done" and document["invoice_status"] in expected, document


if __name__ == "__main__":
    main(sys.argv[1].rstrip("/"), Path(sys.argv[2]) if len(sys.argv) > 2 else SAMPLE)
