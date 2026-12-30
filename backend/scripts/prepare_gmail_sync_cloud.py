"""Build the private Apps Script bundle for a Gmail account already in SmartNotify."""

import argparse
import base64
import gzip
import json
import sys
import unicodedata
from pathlib import Path
from textwrap import wrap

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import classification
from app.gmail_history import GmailAccount, gmail_sources
from app.local_vault import open_history
from app.models import User

TEMPLATE = Path(__file__).resolve().parents[2] / "cloud" / "gmail_sync"


def export_classifier() -> dict:
    classifier = classification.local_classifier()
    vectors, logreg = classifier.pipeline.steps
    weights = logreg[1].coef_.T
    branches = []
    offset = 0
    for _, vectorizer in vectors[1].transformer_list:
        branches.append(
            {
                word: [float(vectorizer.idf_[index]), *weights[offset + index].tolist()]
                for word, index in vectorizer.vocabulary_.items()
            }
        )
        offset += len(vectorizer.vocabulary_)
    characters = map(chr, range(sys.maxunicode + 1))
    combining, fold = [], {}
    for char in characters:
        if unicodedata.combining(char):
            combining.append(char)
        if char.casefold() != char.lower():
            fold[char] = char.casefold()
    return {
        "version": classifier.version,
        "threshold": classifier.threshold,
        "labels": logreg[1].classes_.tolist(),
        "bias": logreg[1].intercept_.tolist(),
        "words": branches[0],
        "characters": branches[1],
        "combining": "".join(combining),
        "fold": fold,
        "french": sorted(classification.FRENCH),
        "english": sorted(classification.ENGLISH),
        "signals": {
            name: getattr(classification, name.upper()).pattern
            for name in ("no_action", "urgent", "deadline", "meeting", "reply", "task")
        },
        "textLimit": classification.TEXT_LIMIT,
    }


def build_bundle(destination: Path, email: str) -> None:
    data = json.dumps(export_classifier(), ensure_ascii=False, separators=(",", ":"))
    encoded = base64.b64encode(gzip.compress(data.encode(), mtime=0)).decode()
    lines = ",\n".join(f"  {json.dumps(line)}" for line in wrap(encoded, 120))
    script = (TEMPLATE / "Code.gs").read_text(encoding="utf-8")
    script += f"\nconst GMAIL_OWNER = {json.dumps(email)};\n"
    script += f"const CLASSIFIER_DATA = [\n{lines}\n].join('');\n"
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "Code.txt").write_text(script, encoding="utf-8")
    manifest = (TEMPLATE / "appsscript.json").read_text(encoding="utf-8")
    (destination / "appsscript.txt").write_text(manifest, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner", default="smartnotify")
    args = parser.parse_args()
    db = open_history()
    if db is None:
        sys.exit("Coffre SmartNotify indisponible.")
    try:
        with db.sessions() as session:
            owner = session.scalar(select(User.id).where(User.username == args.owner))
        sources = (
            [
                state
                for source, state in gmail_sources(db, owner)
                if source.enabled and state.oauth_ciphertext
            ]
            if owner
            else []
        )
        if len(sources) != 1:
            sys.exit("Associe exactement un compte Gmail actif avant la préparation.")
        email = GmailAccount.unseal(db, sources[0].oauth_ciphertext).email
        destination = db.path.parent / "gmail-sync-cloud"
        build_bundle(destination, email)
        print(destination)
    finally:
        db.engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
