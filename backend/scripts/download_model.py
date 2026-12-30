"""Télécharger et vérifier le chargement du modèle tiny multilingual en CPU INT8."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.transcription import load_whisper_model

if __name__ == "__main__":
    print("Initialisation de faster-whisper tiny (multilingue, CPU INT8)...")
    model = load_whisper_model(model_size="tiny",cpu_threads=2)
    assert model is not None
    print("Modèle téléchargé et initialisé. Aucun fichier vocal personnel transmis.")
