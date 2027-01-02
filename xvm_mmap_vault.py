#!/usr/bin/env python3
"""
XVM mmap Persistent Disk Vault (Win32 MapViewOfFile / POSIX mmap).

Inspired by XENO-2765 XPv4 out-of-core mmap architecture:
  - Maps a single append-only binary vault file (`xvm_vault.mmap`) read-only via OS mmap
  - Keeps ONLY lightweight record headers in RAM (~80 bytes/page -> <1 MiB for 10,000 pages)
  - Zero-copy slices compressed payloads directly from mmap on demand
  - Verifies SHA-256 bit-exact integrity on every restore
  - Survives browser restarts -> instant <2 ms XVM HITs on cold start!
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import math
import mmap
import os
import re
import struct
import sys
import threading
import zlib
from typing import IO, Any, Dict, Iterable, Iterator, List, Optional, Tuple

if sys.platform == "win32":
    import ctypes
    import msvcrt
else:
    import fcntl

logger = logging.getLogger(__name__)

RECORD_MAGIC = b"XVM2"
RECORD_MAGIC_V1 = b"XVM1"
TRAILER_MAGIC = b"XVMC"
HEADER_STRUCT = struct.Struct("<4sIII32sI")  # magic(4), url_len(4), blob_len(4), raw_bytes(4), sha256(32), hdr_crc32c(4) = 52 bytes
HEADER_STRUCT_V1 = struct.Struct("<4sIII32s")  # legacy 48-byte XVM1 header
TRAILER_STRUCT = struct.Struct("<4sI")  # magic(4), payload_crc32c(4) = 8 bytes
MAX_URL_BYTES = 65536
_TOK_RE = re.compile(r"[a-z0-9]{2,}")


def _make_crc32c_table() -> Tuple[int, ...]:
    poly = 0x82F63B78
    tbl: List[int] = []
    for i in range(256):
        c = i
        for _ in range(8):
            c = (c >> 1) ^ poly if (c & 1) else (c >> 1)
        tbl.append(c)
    return tuple(tbl)


_CRC32C_TABLE = _make_crc32c_table()


def crc32c(data: bytes | bytearray | memoryview, init: int = 0) -> int:
    """Pure-Python Castagnoli CRC32C."""
    tbl = _CRC32C_TABLE
    c = init ^ 0xFFFFFFFF
    for b in data:
        c = tbl[(c ^ b) & 0xFF] ^ (c >> 8)
    return c ^ 0xFFFFFFFF


@contextlib.contextmanager
def _vault_file_lock(lock_path: str) -> Iterator[None]:
    parent = os.path.dirname(os.path.abspath(lock_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if sys.platform == "win32":
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
        else:
            fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if sys.platform == "win32":
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def embed_text_64(text: str) -> Tuple[float, ...]:
    """
    Fast deterministic 64-D L2-normalized semantic projection (word + char-trigram hashing).
    Zero external ML deps; keeps Tier-2 RAM header at ~64 floats/page while payloads stay on mmap disk.
    """
    vec = [0.0] * 64
    low = (text or "").lower()[:6000]
    tokens = _TOK_RE.findall(low)
    for tok in tokens[:300]:
        h = int.from_bytes(hashlib.blake2b(tok.encode("utf-8"), digest_size=4).digest(), "little")
        idx = h & 63
        sign = 1.0 if ((h >> 6) & 1) == 0 else -1.0
        vec[idx] += sign * 2.0
        if len(tok) >= 4:
            for k in range(min(4, len(tok) - 2)):
                tri = tok[k : k + 3]
                h2 = int.from_bytes(hashlib.blake2b(tri.encode("utf-8"), digest_size=4).digest(), "little")
                vec[h2 & 63] += (1.0 if ((h2 >> 6) & 1) == 0 else -1.0) * 0.6
    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 1e-9:
        inv = 1.0 / norm
        return tuple(v * inv for v in vec)
    return tuple(vec)


def cosine_sim_64(a: Tuple[float, ...], b: Tuple[float, ...]) -> float:
    return sum(x * y for x, y in zip(a, b))


MAX_DECOMPRESSED_BYTES = 64 * 1024 * 1024


def _prefetch_mmap_ranges(
    mm: mmap.mmap,
    file_obj: Optional[IO[bytes]],
    ranges: List[Tuple[int, int]],
    mapped_size: int,
) -> Tuple[str, bool, int]:
    """Issue OS-level predictive NVMe/page-cache prefetch hints for mmap byte ranges.

    Uses ``PrefetchVirtualMemory`` on Windows and ``posix_fadvise(POSIX_FADV_WILLNEED)``
    on POSIX systems. Never leaks a buffer export on ``mm`` and falls back cleanly.
    """
    if not ranges or mapped_size <= 0:
        return "noop", False, 0

    clamped: List[Tuple[int, int]] = []
    total_bytes = 0
    for start, length in ranges:
        if start < 0 or length <= 0 or start >= mapped_size:
            continue
        actual_len = min(length, mapped_size - start)
        if actual_len > 0:
            clamped.append((start, actual_len))
            total_bytes += actual_len
    if not clamped:
        return "noop", False, 0

    if sys.platform == "win32":
        class _PyBuffer(ctypes.Structure):
            _fields_ = [
                ("buf", ctypes.c_void_p),
                ("obj", ctypes.c_void_p),
                ("len", ctypes.c_ssize_t),
                ("itemsize", ctypes.c_ssize_t),
                ("readonly", ctypes.c_int),
                ("ndim", ctypes.c_int),
                ("format", ctypes.c_char_p),
                ("shape", ctypes.c_void_p),
                ("strides", ctypes.c_void_p),
                ("suboffsets", ctypes.c_void_p),
                ("internal", ctypes.c_void_p),
            ]

        class _Win32MemoryRangeEntry(ctypes.Structure):
            _fields_ = [
                ("VirtualAddress", ctypes.c_void_p),
                ("NumberOfBytes", ctypes.c_size_t),
            ]

        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            prefetch_fn = getattr(kernel32, "PrefetchVirtualMemory", None)
            get_proc = getattr(kernel32, "GetCurrentProcess", None)
            if prefetch_fn is None or get_proc is None:
                return "fallback", False, 0
            get_proc.restype = ctypes.c_void_p
            get_proc.argtypes = []
            prefetch_fn.restype = ctypes.c_int
            prefetch_fn.argtypes = [
                ctypes.c_void_p,
                ctypes.c_size_t,
                ctypes.POINTER(_Win32MemoryRangeEntry),
                ctypes.c_ulong,
            ]
            py_buf = _PyBuffer()
            rc_buf = ctypes.pythonapi.PyObject_GetBuffer(ctypes.py_object(mm), ctypes.byref(py_buf), 0)
            if rc_buf != 0:
                ctypes.pythonapi.PyErr_Clear()
                return "fallback", False, 0
            try:
                base_addr = int(py_buf.buf or 0)
                buf_len = int(py_buf.len)
                if base_addr <= 0 or buf_len <= 0:
                    return "fallback", False, 0
                page_size = 4096
                entries = (_Win32MemoryRangeEntry * len(clamped))()
                count = 0
                prefetched = 0
                for start, length in clamped:
                    if start >= buf_len:
                        continue
                    end = min(buf_len, start + length)
                    aligned_start = (start // page_size) * page_size
                    aligned_len = end - aligned_start
                    if aligned_len > 0:
                        entries[count].VirtualAddress = ctypes.c_void_p(base_addr + aligned_start)
                        entries[count].NumberOfBytes = aligned_len
                        count += 1
                        prefetched += end - start
                if count == 0:
                    return "noop", False, 0
                ok = bool(prefetch_fn(get_proc(), count, entries, 0))
                if ok:
                    return "win32_prefetch_virtual_memory", True, prefetched
                return "fallback", False, 0
            finally:
                ctypes.pythonapi.PyBuffer_Release(ctypes.byref(py_buf))
        except Exception:
            return "fallback", False, 0

    fadvise = getattr(os, "posix_fadvise", None)
    willneed = getattr(os, "POSIX_FADV_WILLNEED", 3)
    if fadvise is not None and file_obj is not None:
        try:
            fd = file_obj.fileno()
        except (OSError, ValueError):
            return "fallback", False, 0
        prefetched = 0
        any_ok = False
        for start, length in clamped:
            try:
                fadvise(fd, start, length, willneed)
                prefetched += length
                any_ok = True
            except OSError:
                continue
        if any_ok:
            return "posix_fadvise", True, prefetched
        return "fallback", False, 0

    return "fallback", False, 0


class XVMMmapVault:
    def __init__(self, vault_path: str, max_decompressed_bytes: int = MAX_DECOMPRESSED_BYTES) -> None:
        self.vault_path = vault_path
        self.lock_path = vault_path + ".lock"
        self.max_decompressed_bytes = max(1, int(max_decompressed_bytes))
        parent = os.path.dirname(os.path.abspath(vault_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._lock = threading.Lock()
        # url -> (blob_offset, blob_len, raw_bytes, sha256_bytes)
        self._index: Dict[str, Tuple[int, int, int, bytes]] = {}
        # Tier-2 in-RAM semantic headers: url -> (title, vec64)
        self._sem_index: Dict[str, Tuple[str, Tuple[float, ...]]] = {}
        self._file: Optional[IO[bytes]] = None
        self._mm: Optional[mmap.mmap] = None
        self._mapped_size = 0
        self._mmap_hits = 0
        self._sha256_verifies = 0
        self._recovered_records = 0
        self._skipped_corrupt = 0
        self._active_views = 0
        self._load_index()

    def _close_mmap(self) -> None:
        if self._mm is not None:
            # Raises BufferError atomically if any zero-copy memoryview slice is still exported.
            self._mm.close()
            self._mm = None
            self._active_views = 0
        if self._file is not None:
            try:
                self._file.close()
            except Exception:
                pass
            self._file = None
        self._mapped_size = 0

    def _remap(self) -> None:
        self._close_mmap()
        try:
            fh = open(self.vault_path, "rb")
        except FileNotFoundError:
            return
        try:
            st = os.fstat(fh.fileno())
            if st.st_size <= 0:
                fh.close()
                return
            mm = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
            self._file = fh
            self._mm = mm
            self._mapped_size = st.st_size
        except (ValueError, OSError):
            try:
                fh.close()
            except OSError:
                pass
            self._file = None
            self._mm = None
            self._mapped_size = 0

    def _load_index_locked(self) -> None:
        self._index.clear()
        self._skipped_corrupt = 0
        self._recovered_records = 0
        self._remap()
        if self._mm is None:
            return
        mm = self._mm
        end = self._mapped_size
        hdr_v2_sz = HEADER_STRUCT.size
        hdr_v1_sz = HEADER_STRUCT_V1.size
        tr_sz = TRAILER_STRUCT.size
        pos = 0
        mv = memoryview(mm)
        try:
            while pos < end:
                if pos + 4 > end:
                    break
                magic = mv[pos : pos + 4].tobytes()
                if magic == RECORD_MAGIC and pos + hdr_v2_sz <= end:
                    _m, url_len, blob_len, raw_bytes, sha_b, hdr_crc = HEADER_STRUCT.unpack_from(mm, pos)
                    calc_hdr_crc = crc32c(mv[pos : pos + 48])
                    url_start = pos + hdr_v2_sz
                    blob_start = url_start + url_len
                    tr_start = blob_start + blob_len
                    next_pos = tr_start + tr_sz
                    valid = (
                        calc_hdr_crc == hdr_crc
                        and 0 < url_len <= MAX_URL_BYTES
                        and blob_len <= MAX_DECOMPRESSED_BYTES * 2 + 1024
                        and next_pos <= end
                    )
                    if valid:
                        tr_magic, pay_crc = TRAILER_STRUCT.unpack_from(mm, tr_start)
                        if tr_magic == TRAILER_MAGIC and crc32c(mv[url_start:tr_start]) == pay_crc:
                            url = mv[url_start:blob_start].tobytes().decode("utf-8", errors="replace")
                            self._index[url] = (blob_start, blob_len, raw_bytes, sha_b)
                            if url not in self._sem_index:
                                self._sem_index[url] = (url, embed_text_64(url))
                            if self._skipped_corrupt > 0:
                                self._recovered_records += 1
                            pos = next_pos
                            continue
                    self._skipped_corrupt += 1
                    logger.warning("Corrupt XVM2 vault record at offset %d in %s; resyncing", pos, self.vault_path)
                    nxt = mm.find(RECORD_MAGIC, pos + 1)
                    if nxt == -1:
                        break
                    pos = nxt
                    continue

                if magic == RECORD_MAGIC_V1 and pos + hdr_v1_sz <= end:
                    _m, url_len, blob_len, raw_bytes, sha_b = HEADER_STRUCT_V1.unpack_from(mm, pos)
                    url_start = pos + hdr_v1_sz
                    blob_start = url_start + url_len
                    next_pos = blob_start + blob_len
                    if 0 < url_len <= MAX_URL_BYTES and blob_len <= MAX_DECOMPRESSED_BYTES * 2 + 1024 and next_pos <= end:
                        url = mv[url_start:blob_start].tobytes().decode("utf-8", errors="replace")
                        self._index[url] = (blob_start, blob_len, raw_bytes, sha_b)
                        if url not in self._sem_index:
                            self._sem_index[url] = (url, embed_text_64(url))
                        pos = next_pos
                        continue
                    self._skipped_corrupt += 1
                    nxt = mm.find(RECORD_MAGIC, pos + 1)
                    if nxt == -1:
                        break
                    pos = nxt
                    continue

                self._skipped_corrupt += 1
                logger.warning("Corrupt XVM vault record magic at offset %d in %s; resyncing", pos, self.vault_path)
                nxt = mm.find(RECORD_MAGIC, pos + 1)
                if nxt == -1:
                    break
                pos = nxt
        finally:
            mv.release()

    def _load_index(self) -> None:
        with self._lock, _vault_file_lock(self.lock_path):
            self._load_index_locked()

    def contains(self, url: str) -> bool:
        with self._lock:
            return url in self._index

    def index_semantic(
        self,
        url: str,
        title: str,
        text_preview: str,
        vec: Optional[Tuple[float, ...]] = None,
    ) -> None:
        emb = vec if vec is not None else embed_text_64(f"{title} {url} {text_preview[:1800]}")
        with self._lock:
            self._sem_index[url] = (title[:140] or url, emb)

    def search(self, query: str, top_k: int = 8) -> List[Dict[str, Any]]:
        q = (query or "").strip()
        if not q:
            return []
        q_low = q.lower()
        q_vec = embed_text_64(q)
        scored: List[Tuple[float, str, str]] = []
        with self._lock:
            items = list(self._sem_index.items())
        for url, (title, vec) in items:
            sim = cosine_sim_64(q_vec, vec)
            boost = 0.0
            if q_low in title.lower():
                boost += 0.45
            if q_low in url.lower():
                boost += 0.35
            score = sim + boost
            if score > 0.12:
                scored.append((score, url, title))
        scored.sort(key=lambda x: -x[0])
        return [
            {
                "url": u,
                "title": t,
                "score": round(min(0.99, s), 3),
                "source": "xvm-mmap",
            }
            for s, u, t in scored[:top_k]
        ]

    def put_raw(self, url: str, compressed_blob: bytes, raw_bytes: int, sha256_hex: str) -> None:
        url_b = str(url).encode("utf-8")
        if not url_b or len(url_b) > MAX_URL_BYTES:
            raise ValueError(f"URL byte length out of range (1..{MAX_URL_BYTES})")
        if isinstance(raw_bytes, bool) or not isinstance(raw_bytes, int) or not (0 <= raw_bytes <= 0xFFFFFFFF):
            raise ValueError(f"raw_bytes must be a uint32 integer, got {raw_bytes!r}")
        comp_b = bytes(compressed_blob)
        if len(comp_b) > 0xFFFFFFFF:
            raise ValueError("compressed_blob exceeds uint32 length limit")
        try:
            sha_b = bytes.fromhex(sha256_hex)
        except ValueError as exc:
            raise ValueError("Invalid sha256_hex digest") from exc
        if len(sha_b) != 32:
            raise ValueError(f"Expected 32-byte SHA-256 digest, got {len(sha_b)} bytes")

        # Verify payload size and SHA-256 before persisting
        verify_cap = max(raw_bytes, 1)
        if raw_bytes > self.max_decompressed_bytes:
            raise ValueError(f"raw_bytes {raw_bytes} exceeds max_decompressed_bytes {self.max_decompressed_bytes}")
        try:
            decomp = zlib.decompressobj()
            raw = decomp.decompress(comp_b, verify_cap + 1)
            if len(raw) > verify_cap or decomp.unconsumed_tail:
                raise ValueError("Compressed payload exceeds declared raw_bytes")
            tail = decomp.flush()
            if len(raw) + len(tail) > verify_cap or not decomp.eof:
                raise ValueError("Incomplete or oversized compressed payload")
            if tail:
                raw += tail
        except zlib.error as exc:
            raise ValueError(f"Invalid zlib payload: {exc}") from exc
        if len(raw) != raw_bytes:
            raise ValueError(f"Decompressed size mismatch: got {len(raw)} expected {raw_bytes}")
        if hashlib.sha256(raw).digest() != sha_b:
            raise ValueError("SHA-256 digest mismatch against decompressed payload")

        hdr_prefix = HEADER_STRUCT_V1.pack(RECORD_MAGIC, len(url_b), len(comp_b), raw_bytes, sha_b)
        hdr = hdr_prefix + struct.pack("<I", crc32c(hdr_prefix))
        pay_crc = crc32c(url_b + comp_b)
        trailer = TRAILER_STRUCT.pack(TRAILER_MAGIC, pay_crc)
        record = hdr + url_b + comp_b + trailer

        with self._lock, _vault_file_lock(self.lock_path):
            # Close read-only mmap on Windows before appending cleanly, then remap lazily
            self._close_mmap()
            fd = os.open(self.vault_path, os.O_CREAT | os.O_RDWR | getattr(os, "O_BINARY", 0), 0o600)
            with os.fdopen(fd, "r+b") as fh:
                start_pos = fh.seek(0, os.SEEK_END)
                try:
                    fh.write(record)
                    fh.flush()
                    os.fsync(fh.fileno())
                except Exception:
                    try:
                        fh.seek(start_pos)
                        fh.truncate(start_pos)
                        fh.flush()
                        os.fsync(fh.fileno())
                    except OSError:
                        pass
                    raise
            blob_start = start_pos + HEADER_STRUCT.size + len(url_b)
            self._index[url] = (blob_start, len(comp_b), raw_bytes, sha_b)

    def get(self, url: str) -> Optional[Tuple[bytes, bytes, int, str]]:
        """
        Read compressed slice via internal zero-copy memoryview from OS mmap +
        bounded zlib decompress + SHA-256 bit-exact verify.
        Returns (raw_json_bytes, compressed_blob, raw_bytes, sha256_hex) or None.
        """
        with self._lock, _vault_file_lock(self.lock_path):
            meta = self._index.get(url)
            if meta is None:
                try:
                    cur_sz = os.path.getsize(self.vault_path)
                except OSError:
                    cur_sz = 0
                if cur_sz != self._mapped_size:
                    self._load_index_locked()
                    meta = self._index.get(url)
            if meta is None:
                return None
            blob_start, blob_len, raw_bytes, sha_b = meta
            if raw_bytes > self.max_decompressed_bytes:
                return None
            if self._mm is None or (blob_start + blob_len > self._mapped_size):
                self._remap()
            if self._mm is None or (blob_start + blob_len > self._mapped_size):
                return None
            mv_all = memoryview(self._mm)
            mv_comp = mv_all[blob_start : blob_start + blob_len]
            cap = self.max_decompressed_bytes
            try:
                decomp = zlib.decompressobj()
                raw = decomp.decompress(mv_comp, cap + 1)
                if len(raw) > cap or decomp.unconsumed_tail:
                    return None
                tail = decomp.flush()
                if len(raw) + len(tail) > cap or not decomp.eof:
                    return None
                if tail:
                    raw += tail
                if len(raw) != raw_bytes:
                    logger.warning("Size mismatch for %s in %s: got %d expected %d", url, self.vault_path, len(raw), raw_bytes)
                    return None
                actual = hashlib.sha256(raw).digest()
                if actual != sha_b:
                    logger.warning("SHA-256 mismatch for %s in %s", url, self.vault_path)
                    return None
                comp_bytes = mv_comp.tobytes()
            except zlib.error as exc:
                logger.warning("Corrupt zlib payload for %s in %s: %s", url, self.vault_path, exc)
                return None
            finally:
                mv_comp.release()
                mv_all.release()
            self._mmap_hits += 1
            self._sha256_verifies += 1
            return raw, comp_bytes, raw_bytes, sha_b.hex()

    def get_view(self, key: str) -> Optional[memoryview]:
        """Return a zero-copy read-only ``memoryview`` slice of the compressed mmap payload.

        Callers must call ``view.release()`` (or use ``with vault.open_view(key) as view:`` /
        ``vault.release_view(view)``) before calling ``put_raw()`` or ``close()``; attempting
        to remap or close while a view is still exported safely raises ``BufferError``.
        """
        with self._lock, _vault_file_lock(self.lock_path):
            meta = self._index.get(key)
            if meta is None:
                try:
                    cur_sz = os.path.getsize(self.vault_path)
                except OSError:
                    cur_sz = 0
                if cur_sz != self._mapped_size:
                    self._load_index_locked()
                    meta = self._index.get(key)
            if meta is None:
                return None
            blob_start, blob_len, _raw_bytes, _sha_b = meta
            if self._mm is None or (blob_start + blob_len > self._mapped_size):
                self._remap()
            if self._mm is None or (blob_start + blob_len > self._mapped_size):
                return None
            mv_all = memoryview(self._mm)
            try:
                mv_slice = mv_all[blob_start : blob_start + blob_len]
            finally:
                mv_all.release()
            self._active_views += 1
            self._mmap_hits += 1
            return mv_slice

    def release_view(self, view: Optional[memoryview]) -> None:
        """Release a zero-copy ``memoryview`` obtained from ``get_view()`` / ``iter_views()``."""
        if view is None:
            return
        already_released = False
        try:
            view.release()
        except ValueError:
            already_released = True
        if not already_released:
            with self._lock:
                if self._active_views > 0:
                    self._active_views -= 1

    @contextlib.contextmanager
    def open_view(self, key: str) -> Iterator[Optional[memoryview]]:
        """Context manager yielding a zero-copy read-only view and releasing it on exit."""
        view = self.get_view(key)
        try:
            yield view
        finally:
            self.release_view(view)

    def iter_views(self) -> Iterator[Tuple[str, memoryview]]:
        """Yield ``(key, memoryview)`` direct read-only slices over the current mmap buffer.

        Callers are responsible for releasing yielded views before calling ``put_raw()`` or
        ``close()``.
        """
        slices: List[Tuple[str, memoryview]] = []
        with self._lock, _vault_file_lock(self.lock_path):
            if not self._index:
                return
            if self._mm is None:
                self._remap()
            if self._mm is None:
                return
            mv_all = memoryview(self._mm)
            try:
                for key, (blob_start, blob_len, _raw_bytes, _sha_b) in list(self._index.items()):
                    if blob_start + blob_len > self._mapped_size:
                        continue
                    mv_slice = mv_all[blob_start : blob_start + blob_len]
                    slices.append((key, mv_slice))
                    self._active_views += 1
                    self._mmap_hits += 1
            finally:
                mv_all.release()
        yield from slices

    def prefetch_keys(self, keys: Iterable[str]) -> Dict[str, Any]:
        """Hint the OS to prefetch mmap backing pages for ``keys`` (#350).

        Uses ``PrefetchVirtualMemory`` on Windows and ``posix_fadvise(WILLNEED)`` on POSIX,
        falling back cleanly to a no-op if unsupported. Never retains exported views.
        """
        seen: Dict[str, None] = {}
        for k in keys:
            if isinstance(k, str) and k:
                seen.setdefault(k, None)
        unique_keys = list(seen.keys())
        if not unique_keys:
            return {
                "requested": 0,
                "found": 0,
                "missing": 0,
                "prefetched_bytes": 0,
                "method": "noop",
                "supported": False,
            }

        with self._lock, _vault_file_lock(self.lock_path):
            ranges: List[Tuple[int, int]] = []
            found = 0
            for key in unique_keys:
                meta = self._index.get(key)
                if meta is not None:
                    found += 1
                    blob_start, blob_len, _raw_bytes, _sha_b = meta
                    # Include header immediately preceding url+blob when possible for contiguous read-ahead.
                    rec_start = max(0, blob_start - HEADER_STRUCT.size - min(len(key.encode("utf-8")), MAX_URL_BYTES))
                    rec_len = (blob_start + blob_len + TRAILER_STRUCT.size) - rec_start
                    ranges.append((rec_start, rec_len))
            missing = len(unique_keys) - found
            if not ranges:
                return {
                    "requested": len(unique_keys),
                    "found": 0,
                    "missing": missing,
                    "prefetched_bytes": 0,
                    "method": "noop",
                    "supported": False,
                }
            if self._mm is None:
                self._remap()
            if self._mm is None:
                return {
                    "requested": len(unique_keys),
                    "found": found,
                    "missing": missing,
                    "prefetched_bytes": 0,
                    "method": "fallback",
                    "supported": False,
                }
            method, supported, prefetched_bytes = _prefetch_mmap_ranges(
                self._mm,
                self._file,
                ranges,
                self._mapped_size,
            )
            return {
                "requested": len(unique_keys),
                "found": found,
                "missing": missing,
                "prefetched_bytes": prefetched_bytes,
                "method": method,
                "supported": supported,
            }

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            try:
                disk_bytes = os.path.getsize(self.vault_path)
            except OSError:
                disk_bytes = 0
            return {
                "vault_path": self.vault_path,
                "vault_pages": len(self._index),
                "vault_disk_kb": round(disk_bytes / 1024, 1),
                "mmap_hits": self._mmap_hits,
                "mmap_sha256_verifies": self._sha256_verifies,
                "vault_recovered_records": self._recovered_records,
                "vault_skipped_corrupt": self._skipped_corrupt,
                "active_views": self._active_views,
            }

    def close(self) -> None:
        with self._lock:
            self._close_mmap()
