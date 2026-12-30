"""Assistant local en un clic pour SmartNotify Whisper MVP.

Toutes les commandes s'exécutent sur le PC de l'utilisateur, après ouverture
du fichier INSTALLER_WINDOWS.cmd. Aucun compte de messagerie n'est utilisé.
"""
from __future__ import annotations

import datetime as dt
import os
from pathlib import Path
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / 'backend'
REPORT = ROOT / 'docs' / 'LOCAL_RUN_STATUS.md'
VENV_PYTHON = BACKEND / '.venv' / 'Scripts' / 'python.exe'

def report(install, tests, model, sample, reason):
    REPORT.parent.mkdir(parents=True,exist_ok=True)
    stamp = dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
    lines = [
        '# Résultat de l’exécution locale sous Windows',
        f'Exécution : {stamp}', '',
        '| Vérification | Résultat |','|---|---|',
        f'| Installation Python | {install} |',
        f'| Tests automatisés | {tests} |',
        f'| Chargement du modèle réel | {model} |',
        f'| Transcription de la voix de démonstration | {sample} |',
        '', 'Remarque : ' + reason,
        '', 'Aucun message réel n’est lu ni envoyé par cet installeur.'
    ]
    REPORT.write_text('\n'.join(lines)+'\n',encoding='utf-8')

def command(args, *, cwd=BACKEND):
    print('\n>>', ' '.join(str(a) for a in args))
    subprocess.run([str(a) for a in args],cwd=cwd,check=True)

def create_sample(path: Path):
    """Synthèse vocale offline Windows. Aucune voix privée nécessaire."""
    import base64
    # PowerShell -Command (pas de script .ps1 ou changement de politique).
    escaped = str(path).replace("'", "''")
    script = (
        'Add-Type -AssemblyName System.Speech; '
        '$v = New-Object System.Speech.Synthesis.SpeechSynthesizer; '
        '$voices = @($v.GetInstalledVoices() | ForEach-Object { $_.VoiceInfo }); '
        'if ($voices.Count -eq 0) { throw "Aucune voix Windows installee" }; '
        '$fr = $voices | Where-Object { $_.Culture.Name -like "fr-*" } | Select-Object -First 1; '
        '$en = $voices | Where-Object { $_.Culture.Name -like "en-*" } | Select-Object -First 1; '
        'if ($fr) { $choice = $fr; $phrase = "Bonjour, ceci est un test de transcription SmartNotify AI." } '
        'elseif ($en) { $choice = $en; $phrase = "Hello, this is a transcription test for SmartNotify AI." } '
        'else { $choice = $voices[0]; $phrase = "Hello, this is a transcription test for SmartNotify AI." }; '
        '$v.SelectVoice($choice.Name); '
        f"$v.SetOutputToWaveFile('{escaped}'); "
        '$v.Speak($phrase); $v.Dispose(); '
        'if (!(Test-Path -LiteralPath '+"'"+escaped+"'"+')) { throw "Fichier WAV manquant" }'
    )
    subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],check=True)

def main():
    if sys.platform!='win32':
        print('Installation automatique réservée à Windows.'); return 2
    if sys.version_info[:2] not in {(3,11),(3,12)}:
        print('Python 3.11 ou 3.12 est requis.'); return 2
    install=tests=model=sample='NON EXÉCUTÉ'
    try:
        if not VENV_PYTHON.is_file():
            print('Création de l’environnement Python isolé (.venv)...')
            venv.create(BACKEND/'.venv',with_pip=True)
        command([VENV_PYTHON,'-m','pip','install','--disable-pip-version-check','-r','requirements-dev.txt'])
        install='RÉUSSI'
        command([VENV_PYTHON,'-m','pytest','-q','tests'])
        tests='RÉUSSI (tests applicatifs avec simulation et décodage audio réel)'
        command([VENV_PYTHON,'scripts/download_model.py'])
        model='RÉUSSI (modèle réel CPU INT8)'
        sample_file = ROOT/'.local'/'test_voice.wav'
        sample_file.parent.mkdir(parents=True,exist_ok=True)
        try:
            print('Génération d’une voix de démonstration avec la synthèse Windows...')
            create_sample(sample_file)
            command([VENV_PYTHON,'scripts/transcribe_file.py',sample_file,'--language','auto'])
            sample='RÉUSSI (transcription réelle lancée et terminée)'
        except (subprocess.CalledProcessError,OSError) as exc:
            sample='NON TESTÉ (voix Windows absente ou échec de test)'
            print('Test audio non concluant. Transcription manuelle possible avec TRANSCRIRE_VOCAL_WINDOWS.cmd',exc)
        finally:
            sample_file.unlink(missing_ok=True)
        report(install,tests,model,sample,'Le résultat exact est établi uniquement par cette exécution locale; vérifier la qualité avec de vrais vocaux autorisés.')
        print('\nINSTALLATION TERMINÉE. Rapport:',REPORT)
        return 0
    except (OSError,subprocess.CalledProcessError,RuntimeError) as exc:
        print('ERREUR, installation incomplète:',exc)
        report(install,tests,model,sample,'Erreur : '+str(exc))
        return 1

if __name__=='__main__':
    raise SystemExit(main())
