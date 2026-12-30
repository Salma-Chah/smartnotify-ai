"""Reproducible local benchmark: 100 synthetic messages + 1 PDF + 1 PNG + 1 WAV (isolated DB)."""

from __future__ import annotations

import io
import json
import math
import struct
import sys
import tempfile
import wave
from pathlib import Path
from time import perf_counter

from cryptography.fernet import Fernet
from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select

from app.classification_worker import process_history
from app.db import HistoryDatabase, upgrade_database
from app.extraction_worker import ingest_voluntary_share, process_extractions
from app.file_extraction import current_rss_mb, extract_image, extract_pdf
from app.history import HistoryRepository
from app.history_auth import create_user
from app.history_schemas import MessageCreate
from app.models import ConnectedSource


def _synthetic_pdf() -> bytes:
    w = PdfWriter()
    p = w.add_blank_page(595, 842)
    f = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    fref = w._add_object(f)
    p[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): fref})}
    )
    st = DecodedStreamObject()
    st.set_data(b"BT /F1 12 Tf 72 720 Td (Urgent PFE report due tomorrow 10h) Tj ET")
    p[NameObject("/Contents")] = w._add_object(st)
    b = io.BytesIO()
    w.write(b)
    return b.getvalue()


def _synthetic_png() -> bytes:
    img = Image.new("RGB", (200, 80), color=(255, 255, 255))
    b = io.BytesIO()
    img.save(b, format="PNG")
    return b.getvalue()


def _synthetic_wav() -> bytes:
    b = io.BytesIO()
    with wave.open(b, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(
            b"".join(
                struct.pack("<h", int(10000 * math.sin(2 * math.pi * 440 * i / 16000)))
                for i in range(16000)
            )
        )
    return b.getvalue()


def run_benchmark() -> dict:
    rss_start = current_rss_mb()
    with tempfile.TemporaryDirectory(prefix="smartnotify-bench-") as tmp:
        db = HistoryDatabase(Path(tmp) / "bench.sqlite3", Fernet.generate_key().decode())
        try:
            upgrade_database(db)
            owner = create_user(db, "bench-user", "benchmark-local-password")
            repo = HistoryRepository(db, owner)
            with db.sessions() as s:
                src_id = s.scalar(
                    select(ConnectedSource.id).where(ConnectedSource.user_id == owner)
                )

            t0 = perf_counter()
            templates = [
                "Incident de production urgent. Merci d'intervenir immédiatement.",
                "Peux-tu préparer les slides pour la réunion de jeudi prochain ?",
                "Newsletter mensuelle pour information uniquement, aucune action requise.",
            ]
            for i in range(100):
                repo.add_message(
                    MessageCreate(
                        source_id=src_id,
                        remote_id=f"bench-{i:03d}",
                        subject=f"Sujet {i}",
                        content=templates[i % 3],
                    )
                )
            ingest_ms = round((perf_counter() - t0) * 1000, 1)

            t1 = perf_counter()
            cls_counts = dict(process_history(db, owner))
            classify_ms = round((perf_counter() - t1) * 1000, 1)

            pdf_bytes = _synthetic_pdf()
            t2 = perf_counter()
            pdf_res = extract_pdf(pdf_bytes)
            pdf_ms = round((perf_counter() - t2) * 1000, 1)

            png_bytes = _synthetic_png()
            t3 = perf_counter()
            img_res = extract_image(png_bytes)
            img_ms = round((perf_counter() - t3) * 1000, 1)

            ingest_voluntary_share(
                repo, text="Benchmark PDF", filename="bench.pdf", file_bytes=pdf_bytes
            )
            t4 = perf_counter()
            ext_counts = dict(process_extractions(db, owner))
            worker_ext_ms = round((perf_counter() - t4) * 1000, 1)

            wav_bytes = _synthetic_wav()
            rss_end = current_rss_mb()
            return {
                "messages_ingested": 100,
                "ingest_100_ms": ingest_ms,
                "classify_100_ms": classify_ms,
                "classify_counts": cls_counts,
                "pdf_extract_ms": pdf_ms,
                "pdf_state": pdf_res.state,
                "image_extract_ms": img_ms,
                "image_state": img_res.state,
                "worker_pdf_ms": worker_ext_ms,
                "worker_ext_counts": ext_counts,
                "synthetic_wav_bytes": len(wav_bytes),
                "rss_start_mb": rss_start,
                "rss_end_mb": rss_end,
            }
        finally:
            db.engine.dispose()


if __name__ == "__main__":
    print(json.dumps(run_benchmark(), indent=2, ensure_ascii=False))
