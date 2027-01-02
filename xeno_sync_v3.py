#!/usr/bin/env python3
"""XENO-Browser v8.2 — Tombstone-aware LWW Diff Sync Engine v3 (pure stdlib).

Built on top of ``xeno_v5_utils`` XSYNC2 authenticated encryption
(PBKDF2-HMAC-SHA256 600k + SHA256-CTR + HMAC-SHA256).

Provides (#77):
  - SyncRecord dataclass (collection, key, value, updated_at, tombstone)
  - compute_sync_diff(local_records, remote_records)
  - merge_sync_records(local_records, remote_records) with deterministic LWW tie-break
  - LocalFolderSyncAdapter for atomic encrypted xsync3_bundle.xenc sync
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Union

from xeno_v5_utils import MAX_SYNC_BUNDLE_B64, decrypt_sync_bundle, encrypt_sync_bundle

BUNDLE_FILENAME = "xsync3_bundle.xenc"
SYNC_FORMAT_VERSION = 3
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")

RecordCollection = Union[Mapping[str, "SyncRecord"], Iterable["SyncRecord"]]


@dataclass(frozen=True)
class SyncRecord:
    """Versioned, tombstone-aware sync item with deterministic LWW semantics."""

    collection: str
    key: str
    value: Any
    updated_at: float
    tombstone: bool = False

    def __post_init__(self) -> None:
        col = str(self.collection or "").strip()
        k = str(self.key or "").strip()
        if not col or _CTRL_RE.search(col):
            raise ValueError("SyncRecord.collection must be non-empty and free of control chars")
        if not k or _CTRL_RE.search(k):
            raise ValueError("SyncRecord.key must be non-empty and free of control chars")
        ts = float(self.updated_at)
        if not math.isfinite(ts):
            raise ValueError("SyncRecord.updated_at must be finite")
        object.__setattr__(self, "collection", col)
        object.__setattr__(self, "key", k)
        object.__setattr__(self, "updated_at", ts)
        object.__setattr__(self, "tombstone", bool(self.tombstone))

    @property
    def record_id(self) -> str:
        return f"{self.collection}:{self.key}"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "collection": self.collection,
            "key": self.key,
            "value": self.value,
            "updated_at": self.updated_at,
            "tombstone": self.tombstone,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "SyncRecord":
        if not isinstance(data, Mapping):
            raise ValueError("SyncRecord data must be a mapping")
        return cls(
            collection=str(data.get("collection") or ""),
            key=str(data.get("key") or ""),
            value=data.get("value"),
            updated_at=float(data.get("updated_at", 0.0)),
            tombstone=bool(data.get("tombstone", False)),
        )


def _canonical_value_key(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    except (TypeError, ValueError):
        return repr(value)


def _record_sort_key(rec: SyncRecord) -> tuple[float, int, str]:
    # Deterministic LWW ordering:
    # 1. Newer updated_at wins.
    # 2. On exact timestamp tie, tombstone (delete) beats live record.
    # 3. On remaining tie, canonical JSON lexicographic order guarantees commutativity.
    return (rec.updated_at, 1 if rec.tombstone else 0, _canonical_value_key(rec.value))


def _records_equal(a: SyncRecord, b: SyncRecord) -> bool:
    return (
        a.updated_at == b.updated_at
        and a.tombstone == b.tombstone
        and _canonical_value_key(a.value) == _canonical_value_key(b.value)
    )


def _to_record_map(records: RecordCollection) -> Dict[str, SyncRecord]:
    out: Dict[str, SyncRecord] = {}
    items: Iterable[SyncRecord]
    if isinstance(records, Mapping):
        items = records.values()
    else:
        items = records
    for rec in items:
        if not isinstance(rec, SyncRecord):
            raise TypeError(f"Expected SyncRecord, got {type(rec).__name__}")
        rid = rec.record_id
        prev = out.get(rid)
        if prev is None or _record_sort_key(rec) > _record_sort_key(prev):
            out[rid] = rec
    return out


def merge_sync_records(
    local_records: RecordCollection,
    remote_records: RecordCollection,
) -> Dict[str, SyncRecord]:
    """Merge local and remote SyncRecord sets deterministically using LWW + tombstones."""
    local_map = _to_record_map(local_records)
    remote_map = _to_record_map(remote_records)
    merged: Dict[str, SyncRecord] = {}
    for rid in sorted(set(local_map.keys()) | set(remote_map.keys())):
        loc = local_map.get(rid)
        rem = remote_map.get(rid)
        if loc is None and rem is not None:
            merged[rid] = rem
        elif rem is None and loc is not None:
            merged[rid] = loc
        elif loc is not None and rem is not None:
            if _record_sort_key(rem) > _record_sort_key(loc):
                merged[rid] = rem
            else:
                merged[rid] = loc
    return merged


def compute_sync_diff(
    local_records: RecordCollection,
    remote_records: RecordCollection,
) -> Dict[str, Any]:
    """Compute directional push/pull diff and count resolved LWW conflicts."""
    local_map = _to_record_map(local_records)
    remote_map = _to_record_map(remote_records)
    to_push: List[SyncRecord] = []
    to_pull: List[SyncRecord] = []
    conflicts_resolved = 0

    for rid in sorted(set(local_map.keys()) | set(remote_map.keys())):
        loc = local_map.get(rid)
        rem = remote_map.get(rid)
        if loc is not None and rem is None:
            to_push.append(loc)
        elif rem is not None and loc is None:
            to_pull.append(rem)
        elif loc is not None and rem is not None:
            if _records_equal(loc, rem):
                continue
            conflicts_resolved += 1
            if _record_sort_key(loc) > _record_sort_key(rem):
                to_push.append(loc)
            else:
                to_pull.append(rem)

    return {
        "to_push": to_push,
        "to_pull": to_pull,
        "conflicts_resolved": conflicts_resolved,
    }


def _validate_bundle_filename(filename: str) -> str:
    raw = str(filename or "").strip()
    if not raw or _CTRL_RE.search(raw):
        raise ValueError("Invalid bundle filename")
    if "/" in raw or "\\" in raw or raw in (".", "..") or ".." in raw:
        raise ValueError(f"Path traversal rejected in bundle filename: {raw!r}")
    if os.path.isabs(raw):
        raise ValueError(f"Absolute path rejected in bundle filename: {raw!r}")
    return raw


class LocalFolderSyncAdapter:
    """Atomic encrypted local-folder sync adapter using XSYNC2 envelopes."""

    def __init__(self, folder_path: Union[str, Path]) -> None:
        raw = str(folder_path or "")
        if not raw or "\x00" in raw:
            raise ValueError("Invalid sync folder path")
        self.folder_path = Path(os.path.abspath(raw))

    def _resolve_bundle_path(self, filename: str = BUNDLE_FILENAME) -> Path:
        safe_name = _validate_bundle_filename(filename)
        base_real = os.path.realpath(str(self.folder_path))
        candidate = os.path.join(str(self.folder_path), safe_name)
        cand_real = os.path.realpath(candidate)
        if os.path.commonpath([base_real, cand_real]) != base_real:
            raise ValueError(f"Bundle path escapes sync folder: {filename!r}")
        return Path(candidate)

    def write_bundle(
        self,
        records: RecordCollection,
        passphrase: str,
        *,
        filename: str = BUNDLE_FILENAME,
    ) -> Path:
        rec_map = _to_record_map(records)
        os.makedirs(self.folder_path, exist_ok=True)
        target = self._resolve_bundle_path(filename)
        payload: Dict[str, Any] = {
            "version": SYNC_FORMAT_VERSION,
            "format": "xsync3",
            "updated_at": time.time(),
            "records": [rec_map[k].to_dict() for k in sorted(rec_map.keys())],
        }
        encrypted = encrypt_sync_bundle(payload, passphrase)

        fd, tmp_path = tempfile.mkstemp(
            prefix=".xsync3_", suffix=".tmp", dir=str(self.folder_path)
        )
        try:
            with os.fdopen(fd, "w", encoding="ascii") as fh:
                fh.write(encrypted)
            if sys.platform != "win32":
                try:
                    os.chmod(tmp_path, 0o600)
                except OSError:
                    pass
            os.replace(tmp_path, str(target))
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
        return target

    def read_bundle(
        self,
        passphrase: str,
        *,
        filename: str = BUNDLE_FILENAME,
    ) -> Dict[str, SyncRecord]:
        target = self._resolve_bundle_path(filename)
        if not target.is_file():
            raise FileNotFoundError(f"Sync bundle not found: {target}")
        if target.stat().st_size > MAX_SYNC_BUNDLE_B64 + 1024:
            raise ValueError("Sync bundle file exceeds maximum allowed size")
        blob = target.read_text(encoding="ascii")
        payload = decrypt_sync_bundle(blob, passphrase)
        raw_records = payload.get("records", [])
        if not isinstance(raw_records, list):
            raise ValueError("Invalid xsync3 bundle: 'records' must be a list")
        parsed = [SyncRecord.from_dict(item) for item in raw_records]
        return _to_record_map(parsed)

    def sync_with(
        self,
        local_records: RecordCollection,
        passphrase: str,
        *,
        filename: str = BUNDLE_FILENAME,
    ) -> Dict[str, Any]:
        target = self._resolve_bundle_path(filename)
        remote_records: Dict[str, SyncRecord] = {}
        if target.is_file():
            remote_records = self.read_bundle(passphrase, filename=filename)
        diff = compute_sync_diff(local_records, remote_records)
        merged = merge_sync_records(local_records, remote_records)
        self.write_bundle(merged, passphrase, filename=filename)
        return {
            "to_push": diff["to_push"],
            "to_pull": diff["to_pull"],
            "conflicts_resolved": diff["conflicts_resolved"],
            "merged": merged,
            "bundle_path": str(target),
        }
