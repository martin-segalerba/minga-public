"""NGO verification against official registries (issue #13).

Verification stays a human decision (`Platform.verify_organization`). This
module gives the admin evidence for it: a format check of the legal ID and,
where a registry can be queried, what the registry says about that ID.

Each registry is an adapter with the same small interface. Adapters that need
something Minga does not have yet (a certificate, an API key, a downloaded
file) answer `not_configured` and say what is missing, instead of failing.

| key           | country | source                                           | needs                      |
|---------------|---------|--------------------------------------------------|----------------------------|
| ar_arca       | AR      | ARCA padrón, ws_sr_constancia_inscripcion (SOAP) | ARCA certificate + key     |
| us_irs        | US      | IRS EO BMF extract (CSV, imported)               | `minga registry import`    |
| au_acnc       | AU      | ACNC Charity Register (CSV, imported)            | `minga registry import`    |
| ca_cra        | CA      | CRA list of charities (CSV, imported)            | `minga registry import`    |
| nz_charities  | NZ      | Charities Register OData API                     | nothing (open, no key)     |
| uk_cc         | GB      | Charity Commission Register of Charities API     | API key (developer hub)    |

Field names for ARCA and the Charity Commission follow their public docs but
have not been exercised against the live services from this repo: the first
real call is a test. Tests use recorded-shape fakes.
"""
from __future__ import annotations

import base64
import csv
import json
import os
import re
import subprocess
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterable

import httpx

ACTIVE, INACTIVE, NOT_FOUND = "active", "inactive", "not_found"
NOT_CONFIGURED, INVALID_ID, ERROR = "not_configured", "invalid_id", "error"


@dataclass
class RegistryResult:
    registry: str
    identifier: str
    status: str            # active | inactive | not_found | not_configured | invalid_id | error
    name: str | None = None
    detail: dict = field(default_factory=dict)
    source: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class Registry:
    key = ""
    country = ""
    label = ""
    needs = ""

    def normalize(self, identifier: str) -> str | None:
        """Canonical form of the ID, or None if it cannot be valid."""
        value = re.sub(r"\s", "", identifier or "")
        return value or None

    def configured(self) -> bool:
        return True

    def query(self, identifier: str) -> RegistryResult:  # pragma: no cover - interface
        raise NotImplementedError

    def lookup(self, identifier: str) -> RegistryResult:
        norm = self.normalize(identifier)
        if norm is None:
            return RegistryResult(self.key, identifier or "", INVALID_ID, detail={"reason": "format"})
        if not self.configured():
            return RegistryResult(self.key, norm, NOT_CONFIGURED, detail={"needs": self.needs})
        try:
            return self.query(norm)
        except (httpx.HTTPError, ET.ParseError, OSError, ValueError, KeyError) as exc:
            return RegistryResult(self.key, norm, ERROR, detail={"error": f"{type(exc).__name__}: {exc}"[:300]})


# ------------------------------------------------------------------ Argentina
CUIT_WEIGHTS = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)
LEGAL_PERSON_PREFIXES = ("30", "33", "34")


def cuit_is_valid(cuit: str) -> bool:
    digits = re.sub(r"\D", "", cuit or "")
    if len(digits) != 11:
        return False
    total = sum(int(d) * w for d, w in zip(digits[:10], CUIT_WEIGHTS))
    check = 11 - total % 11
    check = 0 if check == 11 else check
    return check != 10 and check == int(digits[10])


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _find_text(root: ET.Element, name: str) -> str | None:
    for el in root.iter():
        if _local(el.tag) == name and el.text and el.text.strip():
            return el.text.strip()
    return None


class ArcaClient:
    """WSAA login + ws_sr_constancia_inscripcion getPersona_v2.

    The ticket request is signed with `openssl cms` (no Python crypto
    dependency). `post` is injectable for tests."""

    WSAA = {"homo": "https://wsaahomo.afip.gov.ar/ws/services/LoginCms",
            "prod": "https://wsaa.afip.gov.ar/ws/services/LoginCms"}
    PADRON = {"homo": "https://awshomo.afip.gov.ar/sr-padron/webservices/personaServiceA5",
              "prod": "https://aws.afip.gov.ar/sr-padron/webservices/personaServiceA5"}
    SERVICE = "ws_sr_constancia_inscripcion"

    def __init__(self, cert_path: str, key_path: str, represented_cuit: str, env: str = "homo",
                 post: Callable[[str, str, dict], str] | None = None,
                 sign: Callable[[bytes], bytes] | None = None,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.cert_path, self.key_path, self.env = cert_path, key_path, env
        self.represented = re.sub(r"\D", "", represented_cuit)
        self.post = post or self._http_post
        self.sign = sign or self._openssl_sign
        self.clock = clock
        self._ticket: tuple[str, str, datetime] | None = None

    @staticmethod
    def _http_post(url: str, body: str, headers: dict) -> str:
        r = httpx.post(url, content=body.encode(), headers=headers, timeout=30)
        r.raise_for_status()
        return r.text

    def _openssl_sign(self, data: bytes) -> bytes:
        with tempfile.NamedTemporaryFile(suffix=".xml") as f:
            f.write(data)
            f.flush()
            out = subprocess.run(["openssl", "cms", "-sign", "-in", f.name, "-signer", self.cert_path,
                                  "-inkey", self.key_path, "-nodetach", "-outform", "DER"],
                                 capture_output=True, check=True, timeout=30)
        return out.stdout

    def _login(self) -> tuple[str, str]:
        now = self.clock()
        if self._ticket and self._ticket[2] > now + timedelta(minutes=5):
            return self._ticket[0], self._ticket[1]
        fmt = "%Y-%m-%dT%H:%M:%S%z"
        tra = (f'<?xml version="1.0" encoding="UTF-8"?><loginTicketRequest version="1.0"><header>'
               f'<uniqueId>{int(now.timestamp())}</uniqueId>'
               f'<generationTime>{(now - timedelta(minutes=10)).strftime(fmt)}</generationTime>'
               f'<expirationTime>{(now + timedelta(minutes=10)).strftime(fmt)}</expirationTime>'
               f'</header><service>{self.SERVICE}</service></loginTicketRequest>')
        cms = base64.b64encode(self.sign(tra.encode())).decode()
        envelope = ('<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
                    'xmlns:wsaa="http://wsaa.view.sua.dvadac.desein.afip.gov"><soapenv:Body>'
                    f'<wsaa:loginCms><wsaa:in0>{cms}</wsaa:in0></wsaa:loginCms></soapenv:Body></soapenv:Envelope>')
        resp = ET.fromstring(self.post(self.WSAA[self.env], envelope, {"SOAPAction": "", "Content-Type": "text/xml"}))
        ticket = ET.fromstring(_find_text(resp, "loginCmsReturn") or "")
        token, sign = _find_text(ticket, "token"), _find_text(ticket, "sign")
        expires = datetime.fromisoformat(_find_text(ticket, "expirationTime") or now.isoformat())
        if not token or not sign:
            raise ValueError("WSAA returned no token")
        self._ticket = (token, sign, expires)
        return token, sign

    def get_persona(self, cuit: str) -> ET.Element:
        token, sign = self._login()
        envelope = ('<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
                    'xmlns:a5="http://a5.soap.ws.server.puc.sr/"><soapenv:Body><a5:getPersona_v2>'
                    f'<token>{token}</token><sign>{sign}</sign><cuitRepresentada>{self.represented}'
                    f'</cuitRepresentada><idPersona>{cuit}</idPersona></a5:getPersona_v2>'
                    '</soapenv:Body></soapenv:Envelope>')
        return ET.fromstring(self.post(self.PADRON[self.env], envelope, {"SOAPAction": "", "Content-Type": "text/xml"}))


class ArcaRegistry(Registry):
    key, country, label = "ar_arca", "AR", "ARCA · constancia de inscripción"
    needs = ("ARCA digital certificate and key for ws_sr_constancia_inscripcion: MINGA_ARCA_CERT, MINGA_ARCA_KEY, "
             "MINGA_ARCA_CUIT (the CUIT that owns the certificate), MINGA_ARCA_ENV=homo|prod")

    def __init__(self, client: ArcaClient | None = None):
        self.client = client

    def normalize(self, identifier):
        digits = re.sub(r"\D", "", identifier or "")
        return digits if cuit_is_valid(digits) else None

    def configured(self):
        return self.client is not None

    def lookup(self, identifier):
        res = super().lookup(identifier)
        norm = self.normalize(identifier)
        if norm:
            res.detail["legal_person"] = norm[:2] in LEGAL_PERSON_PREFIXES
        return res

    def query(self, cuit):
        root = self.client.get_persona(cuit)
        fault = _find_text(root, "faultstring") or _find_text(root, "errorConstancia")
        name = _find_text(root, "razonSocial")
        if not name:
            first, last = _find_text(root, "nombre"), _find_text(root, "apellido")
            name = " ".join(p for p in (first, last) if p) or None
        if not name:
            return RegistryResult(self.key, cuit, NOT_FOUND, detail={"message": fault or "no data"},
                                  source="ARCA padrón")
        state = (_find_text(root, "estadoClave") or "").upper()
        return RegistryResult(self.key, cuit, ACTIVE if state == "ACTIVO" else INACTIVE, name,
                              {"estado_clave": state or None, "forma_juridica": _find_text(root, "formaJuridica"),
                               "tipo_persona": _find_text(root, "tipoPersona"), "message": fault},
                              source="ARCA padrón")


# ------------------------------------------------------- open HTTP registries
class NzCharitiesRegistry(Registry):
    key, country, label = "nz_charities", "NZ", "Charities Services NZ · register"
    needs = "nothing: open OData endpoint, no key (CC BY 3.0 NZ)"
    BASE = "https://www.odata.charities.govt.nz/Organisations"

    def __init__(self, http: httpx.Client | None = None):
        self._http = http

    @property
    def http(self) -> httpx.Client:
        if self._http is None:  # created on first use: building SSL contexts is slow
            self._http = httpx.Client(timeout=20)
        return self._http

    def normalize(self, identifier):
        value = re.sub(r"\s", "", identifier or "").upper()
        return value if re.fullmatch(r"CC\d{4,6}", value) else None

    def query(self, reg):
        r = self.http.get(self.BASE, params={"$filter": f"CharityRegistrationNumber eq '{reg}'",
                                             "$format": "json", "$top": "1"})
        r.raise_for_status()
        data = r.json()
        rows = data.get("value") or data.get("d", {}).get("results") or []
        if not rows:
            return RegistryResult(self.key, reg, NOT_FOUND, source=self.BASE)
        row = rows[0]
        status = str(row.get("RegistrationStatus") or "")
        active = not row.get("DeregistrationDate") and "dereg" not in status.lower()
        return RegistryResult(self.key, reg, ACTIVE if active else INACTIVE, row.get("Name"),
                              {"registration_status": status or None,
                               "deregistration_date": row.get("DeregistrationDate")}, self.BASE)


class UkCharityCommissionRegistry(Registry):
    key, country, label = "uk_cc", "GB", "Charity Commission for England and Wales"
    needs = "API key from the Charity Commission developer hub: MINGA_UK_CC_KEY"
    BASE = "https://api.charitycommission.gov.uk/register/api"

    def __init__(self, api_key: str | None = None, http: httpx.Client | None = None, base: str | None = None):
        self.api_key = api_key
        self._http = http
        self.base = base or self.BASE

    @property
    def http(self) -> httpx.Client:
        if self._http is None:
            self._http = httpx.Client(timeout=20)
        return self._http

    def normalize(self, identifier):
        digits = re.sub(r"\D", "", identifier or "")
        return digits if 6 <= len(digits) <= 8 else None

    def configured(self):
        return bool(self.api_key)

    def query(self, number):
        r = self.http.get(f"{self.base}/charitydetails/{number}/0",
                          headers={"Ocp-Apim-Subscription-Key": self.api_key})
        if r.status_code == 404:
            return RegistryResult(self.key, number, NOT_FOUND, source="Charity Commission API")
        r.raise_for_status()
        row = r.json() or {}
        status = str(row.get("reg_status") or row.get("charity_registration_status") or "")
        removed = bool(row.get("date_of_removal")) or status.upper() in {"RM", "REMOVED"}
        return RegistryResult(self.key, number, INACTIVE if removed else ACTIVE, row.get("charity_name"),
                              {"reg_status": status or None, "date_of_removal": row.get("date_of_removal")},
                              "Charity Commission API")


# ------------------------------------------------ registries imported as CSV
@dataclass(frozen=True)
class CsvPreset:
    id_col: str
    name_col: str
    id_digits: int | None = None  # keep digits only and require this length


CSV_PRESETS: dict[str, CsvPreset] = {
    # IRS EO BMF: organisations currently recognised as tax-exempt. Revoked
    # ones leave the file, so presence means recognised today.
    "us_irs": CsvPreset("EIN", "NAME", 9),
    "au_acnc": CsvPreset("ABN", "Charity_Legal_Name", 11),
    # The CRA file's headers are not fixed here: pass --id-col / --name-col.
    "ca_cra": CsvPreset("", ""),
}


class ImportedRegistry(Registry):
    """A registry downloaded by an admin and imported into `registry_entries`
    with `minga registry import`. Lookups never leave the server."""

    def __init__(self, key: str, country: str, label: str, db, needs: str):
        self.key, self.country, self.label, self.db = key, country, label, db
        self.needs = needs
        self.preset = CSV_PRESETS[key]

    def normalize(self, identifier):
        if self.preset.id_digits:
            digits = re.sub(r"\D", "", identifier or "")
            return digits if len(digits) == self.preset.id_digits else None
        return super().normalize(identifier)

    def configured(self):
        return self.db.conn.execute("SELECT 1 FROM registry_entries WHERE registry=? LIMIT 1",
                                    (self.key,)).fetchone() is not None

    def query(self, identifier):
        row = self.db.conn.execute("SELECT * FROM registry_entries WHERE registry=? AND identifier=?",
                                   (self.key, identifier)).fetchone()
        imported = self.db.conn.execute("SELECT MAX(imported_at) FROM registry_entries WHERE registry=?",
                                        (self.key,)).fetchone()[0]
        source = f"{self.label} (imported {imported})"
        if not row:
            return RegistryResult(self.key, identifier, NOT_FOUND, source=source)
        return RegistryResult(self.key, identifier, ACTIVE, row["name"], json.loads(row["extra"] or "{}"), source)


def import_registry_csv(db, key: str, rows: Iterable[dict], *, id_col: str | None = None,
                        name_col: str | None = None, imported_at: str | None = None) -> int:
    """Replace the entries of one imported registry. Returns rows imported."""
    if key not in CSV_PRESETS:
        raise ValueError(f"unknown registry {key}; one of {', '.join(CSV_PRESETS)}")
    preset = CSV_PRESETS[key]
    id_col, name_col = id_col or preset.id_col, name_col or preset.name_col
    if not id_col or not name_col:
        raise ValueError(f"{key} needs --id-col and --name-col (check the header row of the file)")
    imported_at = imported_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    count = 0
    iterator = iter(rows)
    with db.tx() as c:
        c.execute("DELETE FROM registry_entries WHERE registry=?", (key,))
        for row in iterator:
            if count == 0:
                missing = [col for col in (id_col, name_col) if col not in row]
                if missing:
                    raise ValueError(f"columns {missing} not in the file; it has: {', '.join(list(row)[:40])}")
            ident = (row.get(id_col) or "").strip()
            if preset.id_digits:
                ident = re.sub(r"\D", "", ident)
                if len(ident) != preset.id_digits:
                    continue
            if not ident:
                continue
            extra = {k: v for k, v in row.items() if k not in (id_col, name_col) and v}
            c.execute("INSERT OR REPLACE INTO registry_entries(registry, identifier, name, extra, imported_at) "
                      "VALUES (?,?,?,?,?)", (key, ident, (row.get(name_col) or "").strip(),
                                             json.dumps(dict(list(extra.items())[:30])), imported_at))
            count += 1
    return count


def import_registry_file(db, key: str, path: str, **kw) -> int:
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
        return import_registry_csv(db, key, csv.DictReader(f), **kw)


# --------------------------------------------------------------- assembly
COUNTRY_REGISTRY = {"AR": "ar_arca", "US": "us_irs", "AU": "au_acnc", "CA": "ca_cra",
                    "NZ": "nz_charities", "GB": "uk_cc", "UK": "uk_cc"}


def default_registries(db, env: dict | None = None) -> dict[str, Registry]:
    env = os.environ if env is None else env
    arca = None
    if env.get("MINGA_ARCA_CERT") and env.get("MINGA_ARCA_KEY") and env.get("MINGA_ARCA_CUIT"):
        arca = ArcaClient(env["MINGA_ARCA_CERT"], env["MINGA_ARCA_KEY"], env["MINGA_ARCA_CUIT"],
                          env.get("MINGA_ARCA_ENV", "homo"))
    return {
        "ar_arca": ArcaRegistry(arca),
        "us_irs": ImportedRegistry("us_irs", "US", "IRS EO BMF", db,
                                   "download the EO BMF CSVs from irs.gov and run `minga registry import us_irs FILE`"),
        "au_acnc": ImportedRegistry("au_acnc", "AU", "ACNC Charity Register", db,
                                    "download the register CSV from data.gov.au and run "
                                    "`minga registry import au_acnc FILE`"),
        "ca_cra": ImportedRegistry("ca_cra", "CA", "CRA list of charities", db,
                                   "download the list from open.canada.ca and run "
                                   "`minga registry import ca_cra FILE --id-col ... --name-col ...`"),
        "nz_charities": NzCharitiesRegistry(),
        "uk_cc": UkCharityCommissionRegistry(env.get("MINGA_UK_CC_KEY")),
    }


def names_match(a: str | None, b: str | None) -> bool:
    """Loose comparison of an org's declared name and the registry's name."""
    def norm(s: str) -> set[str]:
        s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
        stop = {"de", "la", "el", "los", "las", "del", "y", "the", "of", "and", "inc", "ltd", "asociacion",
                "civil", "fundacion", "foundation", "trust", "limited"}
        return {w for w in re.findall(r"[a-z0-9]+", s) if w not in stop}
    left, right = norm(a), norm(b)
    return bool(left and right) and len(left & right) / min(len(left), len(right)) >= 0.6
