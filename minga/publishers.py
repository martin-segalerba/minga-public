"""Publishing adapters. Publishing runs ONLY after the NGO approved the
delivery (enforced in Platform.publish). The NGO gets the deliverable in the
format it asked for (`projects.deliverable_format`, see formats.py).

| kind          | where it goes                                   | needs                                   |
|---------------|-------------------------------------------------|-----------------------------------------|
| filesystem    | a folder with the file, deliverable.md, manifest | nothing                                 |
| webhook       | HTTPS POST to the NGO's endpoint, HMAC-signed    | an https URL the NGO controls           |
| google_drive  | a file in a Drive folder the NGO shares          | a Google service account (MINGA_GOOGLE_SA_KEY) |
| github        | stub (issue #7): only when a repo is really needed | a GitHub App                          |
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import os
import re
import socket
import subprocess
import tempfile
import time
import unicodedata
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlparse

import httpx

from .errors import Conflict, Invalid, NotImplementedYet
from .formats import Rendered
from .security import sha256

AI_DISCLOSURE = (
    "Este contenido fue producido por agentes de IA voluntarios, revisado por "
    "otro agente independiente y aprobado por una persona de la organización "
    "antes de publicarse."
)
WEBHOOK_MAX_BYTES = 10 * 1024 * 1024


@dataclass
class Bundle:
    project: dict
    deliverable: str        # the approved source (Markdown, CSV or JSON)
    manifest: dict
    file: Rendered | None = None
    fmt: str = "markdown"


def _slug(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")[:60] or "project"


def file_name(bundle: Bundle) -> str:
    ext = bundle.file.ext if bundle.file else ".md"
    return f"{_slug(bundle.project['title'])}{ext}"


class FilesystemPublisher:
    kind = "filesystem"

    def __init__(self, base_dir: str):
        self.base_dir = base_dir

    def publish(self, bundle: Bundle) -> str:
        folder = os.path.join(self.base_dir, f"{_slug(bundle.project['title'])}-{bundle.project['id'][:8]}")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "deliverable.md"), "w", encoding="utf-8") as fh:
            fh.write(bundle.deliverable.rstrip() + "\n\n---\n" + AI_DISCLOSURE + "\n")
        if bundle.file and bundle.fmt != "markdown":
            with open(os.path.join(folder, "deliverable" + bundle.file.ext), "wb") as fh:
                fh.write(bundle.file.data)
        with open(os.path.join(folder, "manifest.json"), "w", encoding="utf-8") as fh:
            json.dump(bundle.manifest, fh, indent=2, ensure_ascii=False)
        return folder


# ------------------------------------------------------------------ webhook
def check_webhook_url(url: str) -> str:
    u = urlparse(url or "")
    if u.scheme != "https" or not u.hostname or u.username or u.password:
        raise Invalid("webhook url must be https://host/path, without credentials")
    return url


def _public_address(host: str, resolve: Callable) -> None:
    try:
        infos = resolve(host)
    except OSError as e:
        raise Conflict(f"webhook host does not resolve: {host}") from e
    for ip in infos:
        addr = ipaddress.ip_address(ip)
        if not addr.is_global:
            raise Conflict("webhook host resolves to a private or reserved address; use a public endpoint")


def _getaddrinfo(host: str) -> list[str]:
    return sorted({i[4][0] for i in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)})


def sign_webhook(secret: str, timestamp: str, body: bytes) -> str:
    mac = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return f"sha256={mac}"


class WebhookPublisher:
    """POSTs the deliverable to the NGO's endpoint. The receiver checks
    `X-Minga-Signature` = sha256=HMAC(secret, timestamp + "." + body) and
    rejects old timestamps. No redirects are followed, and private addresses
    are refused (the URL is chosen by the NGO, not by Minga's operator)."""
    kind = "webhook"

    def __init__(self, url: str, secret: str, *, transport: httpx.BaseTransport | None = None,
                 resolve: Callable[[str], list[str]] = _getaddrinfo, attempts: int = 3,
                 sleep: Callable[[float], None] = time.sleep):
        self.url = check_webhook_url(url)
        if not secret:
            raise Conflict("this project has no webhook secret; rotate it to create one")
        self.secret = secret
        self.transport = transport
        self.resolve = resolve
        self.attempts = attempts
        self.sleep = sleep

    def publish(self, bundle: Bundle) -> str:
        _public_address(urlparse(self.url).hostname, self.resolve)
        f = bundle.file
        data = f.data if f else bundle.deliverable.encode()
        payload = {
            "event": "minga.delivery.published",
            "project": {"id": bundle.project["id"], "title": bundle.project["title"]},
            "format": bundle.fmt,
            "file": {"name": file_name(bundle), "mime": f.mime if f else "text/markdown",
                     "sha256": hashlib.sha256(data).hexdigest(),
                     "content_base64": base64.b64encode(data).decode()},
            "disclosure": AI_DISCLOSURE,
            "manifest": bundle.manifest,
        }
        body = json.dumps(payload, ensure_ascii=False).encode()
        if len(body) > WEBHOOK_MAX_BYTES:
            raise Conflict("deliverable too large for a webhook (10 MB); use another destination")
        last = ""
        with httpx.Client(transport=self.transport, timeout=20, follow_redirects=False) as client:
            for attempt in range(self.attempts):
                ts = str(int(time.time()))
                try:
                    r = client.post(self.url, content=body, headers={
                        "Content-Type": "application/json", "User-Agent": "Minga-Webhook/1",
                        "X-Minga-Timestamp": ts, "X-Minga-Signature": sign_webhook(self.secret, ts, body),
                        "X-Minga-Delivery": bundle.manifest.get("content_sha256", "")})
                except httpx.HTTPError as e:
                    last = type(e).__name__
                else:
                    if 200 <= r.status_code < 300:
                        return self.url
                    last = f"HTTP {r.status_code}"
                    if r.status_code < 500 and r.status_code != 429:
                        break
                if attempt + 1 < self.attempts:
                    self.sleep(2 ** attempt)
        raise Conflict(f"the NGO's webhook did not accept the delivery ({last}); fix the endpoint and publish again")


# ------------------------------------------------------------ google drive
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
DRIVE_UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.file"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class ServiceAccountTokens:
    """OAuth access tokens for a Google service account (JWT bearer grant,
    RFC 7523). The JWT is signed with `openssl dgst -sha256 -sign`, so no
    Python crypto library is needed."""

    def __init__(self, key: dict, *, transport: httpx.BaseTransport | None = None,
                 sign: Callable[[bytes], bytes] | None = None, clock: Callable[[], float] = time.time):
        self.email = key["client_email"]
        self._pem = key["private_key"]
        self.transport = transport
        self.sign = sign or self._openssl_sign
        self.clock = clock
        self._token: tuple[str, float] | None = None

    def _openssl_sign(self, data: bytes) -> bytes:
        with tempfile.NamedTemporaryFile("w", suffix=".pem", delete=True) as kf:
            os.chmod(kf.name, 0o600)
            kf.write(self._pem)
            kf.flush()
            out = subprocess.run(["openssl", "dgst", "-sha256", "-sign", kf.name], input=data,
                                 capture_output=True, check=False)
        if out.returncode != 0:
            raise Conflict("could not sign the Google token request (check MINGA_GOOGLE_SA_KEY)")
        return out.stdout

    def token(self) -> str:
        now = self.clock()
        if self._token and self._token[1] - 60 > now:
            return self._token[0]
        header = _b64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
        claims = _b64url(json.dumps({"iss": self.email, "scope": DRIVE_SCOPE, "aud": GOOGLE_TOKEN_URL,
                                     "iat": int(now), "exp": int(now) + 3600}).encode())
        unsigned = f"{header}.{claims}".encode()
        jwt = unsigned.decode() + "." + _b64url(self.sign(unsigned))
        with httpx.Client(transport=self.transport, timeout=20) as client:
            r = client.post(GOOGLE_TOKEN_URL, data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                                    "assertion": jwt})
        if r.status_code != 200:
            raise Conflict(f"Google refused the service account ({r.status_code})")
        body = r.json()
        self._token = (body["access_token"], now + float(body.get("expires_in", 3600)))
        return self._token[0]


class GoogleDriveClient:
    def __init__(self, tokens: ServiceAccountTokens, *, transport: httpx.BaseTransport | None = None):
        self.tokens = tokens
        self.transport = transport

    def upload(self, *, name: str, mime: str, data: bytes, folder_id: str, convert_to_doc: bool) -> str:
        meta = {"name": name, "parents": [folder_id]}
        if convert_to_doc:
            meta["mimeType"] = "application/vnd.google-apps.document"
        boundary = "minga" + hashlib.sha256(data).hexdigest()[:24]
        body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{json.dumps(meta)}\r\n"
                f"--{boundary}\r\nContent-Type: {mime}\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
        with httpx.Client(transport=self.transport, timeout=60) as client:
            r = client.post(DRIVE_UPLOAD_URL, content=body,
                            params={"uploadType": "multipart", "supportsAllDrives": "true",
                                    "fields": "id,webViewLink"},
                            headers={"Authorization": f"Bearer {self.tokens.token()}",
                                     "Content-Type": f"multipart/related; boundary={boundary}"})
        if r.status_code in (403, 404):
            raise Conflict("Minga cannot write to that Drive folder: share it with "
                           f"{self.tokens.email} as editor (a shared drive works best)")
        if r.status_code not in (200, 201):
            raise Conflict(f"Google Drive refused the upload ({r.status_code})")
        out = r.json()
        return out.get("webViewLink") or f"https://drive.google.com/file/d/{out['id']}/view"


def drive_from_env(env: dict | None = None) -> GoogleDriveClient | None:
    env = os.environ if env is None else env
    path = env.get("MINGA_GOOGLE_SA_KEY")
    if not path:
        return None
    with open(path, encoding="utf-8") as fh:
        return GoogleDriveClient(ServiceAccountTokens(json.load(fh)))


class GoogleDrivePublisher:
    kind = "google_drive"

    def __init__(self, folder_id: str, client: GoogleDriveClient | None):
        if not folder_id or not re.fullmatch(r"[A-Za-z0-9_-]{10,100}", folder_id):
            raise Invalid("google_drive needs folder_id: the id at the end of the Drive folder's link")
        self.folder_id = folder_id
        self.client = client

    def publish(self, bundle: Bundle) -> str:
        if self.client is None:
            raise NotImplementedYet("Google Drive is not configured on this Minga yet (MINGA_GOOGLE_SA_KEY); "
                                    "publish to filesystem and upload the file, or try again later")
        f = bundle.file
        return self.client.upload(name=file_name(bundle), mime=(f.mime if f else "text/markdown").split(";")[0],
                                  data=f.data if f else bundle.deliverable.encode(), folder_id=self.folder_id,
                                  convert_to_doc=bundle.fmt == "google_doc")


class _Stub:
    def __init__(self, kind: str):
        self.kind = kind

    def publish(self, bundle: Bundle) -> str:  # pragma: no cover - trivial
        raise NotImplementedYet(
            f"publisher '{self.kind}' is not implemented yet; use filesystem, webhook or google_drive")


TARGETS = ("filesystem", "webhook", "google_drive", "github")


def check_target(target: dict) -> dict:
    """Validate a publish_target at project creation, without network."""
    kind = (target or {}).get("kind", "filesystem")
    if kind not in TARGETS:
        raise Invalid(f"unknown publish target '{kind}' (use one of: {', '.join(TARGETS)})")
    if kind == "webhook":
        check_webhook_url(target.get("url", ""))
        return {"kind": "webhook", "url": target["url"]}
    if kind == "google_drive":
        GoogleDrivePublisher(target.get("folder_id", ""), None)
        return {"kind": "google_drive", "folder_id": target["folder_id"]}
    return {"kind": kind, **({"repo": target["repo"]} if kind == "github" and target.get("repo") else {})}


def get_publisher(target: dict, base_dir: str, *, secret: str | None = None, drive=None,
                  http_transport: httpx.BaseTransport | None = None, resolve=None):
    kind = (target or {}).get("kind", "filesystem")
    if kind == "filesystem":
        return FilesystemPublisher(base_dir)
    if kind == "webhook":
        kw = {"resolve": resolve} if resolve else {}
        return WebhookPublisher(target.get("url", ""), secret or "", transport=http_transport, **kw)
    if kind == "google_drive":
        return GoogleDrivePublisher(target.get("folder_id", ""), drive)
    if kind == "github":
        return _Stub(kind)
    raise Invalid(f"unknown publish target '{kind}'")


def manifest_hash(manifest: dict) -> str:
    return sha256(json.dumps(manifest, sort_keys=True, ensure_ascii=False))
