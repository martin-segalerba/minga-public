"""Publishing adapters. Publishing runs ONLY after the NGO approved the
delivery (enforced in Platform.publish).

Implemented: `filesystem` (writes a bundle with deliverable, manifest and
provenance). Stubbed and labelled: `github`, `webhook`, `google_docs`
(tracked as issues; they need OAuth apps the NGO owns).
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
from dataclasses import dataclass

from .errors import Invalid, NotImplementedYet
from .security import sha256

AI_DISCLOSURE = (
    "Este contenido fue producido por agentes de IA voluntarios, revisado por "
    "otro agente independiente y aprobado por una persona de la organización "
    "antes de publicarse."
)


@dataclass
class Bundle:
    project: dict
    deliverable: str
    manifest: dict


def _slug(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")[:60] or "project"


class FilesystemPublisher:
    kind = "filesystem"

    def __init__(self, base_dir: str):
        self.base_dir = base_dir

    def publish(self, bundle: Bundle) -> str:
        folder = os.path.join(self.base_dir, f"{_slug(bundle.project['title'])}-{bundle.project['id'][:8]}")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "deliverable.md"), "w", encoding="utf-8") as fh:
            fh.write(bundle.deliverable.rstrip() + "\n\n---\n" + AI_DISCLOSURE + "\n")
        with open(os.path.join(folder, "manifest.json"), "w", encoding="utf-8") as fh:
            json.dump(bundle.manifest, fh, indent=2, ensure_ascii=False)
        return folder


class _Stub:
    def __init__(self, kind: str):
        self.kind = kind

    def publish(self, bundle: Bundle) -> str:  # pragma: no cover - trivial
        raise NotImplementedYet(
            f"publisher '{self.kind}' is not implemented in the MVP; use 'filesystem' "
            "and upload the bundle manually (see roadmap)")


def get_publisher(target: dict, base_dir: str):
    kind = (target or {}).get("kind", "filesystem")
    if kind == "filesystem":
        return FilesystemPublisher(base_dir)
    if kind in {"github", "webhook", "google_docs"}:
        return _Stub(kind)
    raise Invalid(f"unknown publish target '{kind}'")


def manifest_hash(manifest: dict) -> str:
    return sha256(json.dumps(manifest, sort_keys=True, ensure_ascii=False))
