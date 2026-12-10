"""Mises à jour de Vigie : moteur web (Chromium via PySide6), traduction, liste de blocage.

La vérification interroge le dépôt officiel des paquets Python (pypi.org) avec pip, en mode
« essai à blanc » : rien n'est installé tant que l'utilisateur n'a pas cliqué sur le bouton.
"""

import json
import os
import subprocess
import sys
import time

from . import blocage
from .reglages import BLOCKLIST_FILE

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REQUIREMENTS = os.path.join(ROOT, "requirements.txt")
BLOCKLIST_MAX_AGE = 7 * 24 * 3600     # liste de blocage rafraîchie chaque semaine
CHECK_INTERVAL = 24 * 3600            # vérification automatique : une fois par jour au plus
NAMES = {"pyside6": "moteur web (Chromium)", "pyside6-essentials": "moteur web (Chromium)",
         "pyside6-addons": "moteur web (Chromium)", "shiboken6": "moteur web (Chromium)",
         "ctranslate2": "traduction", "sentencepiece": "traduction"}


def _pip(*args, timeout=900):
    env = dict(os.environ, PIP_DISABLE_PIP_VERSION_CHECK="1", PIP_NO_INPUT="1")
    return subprocess.run([sys.executable, "-m", "pip", *args], capture_output=True, text=True,
                          timeout=timeout, env=env)


def _ensure_pip():
    """pip est fourni avec Python ; il est installé hors ligne s'il manque."""
    import importlib.util
    if importlib.util.find_spec("pip"):
        return
    r = subprocess.run([sys.executable, "-m", "ensurepip", "--upgrade"], capture_output=True,
                       text=True, timeout=300)
    if r.returncode != 0:
        raise RuntimeError("pip n'a pas pu être installé :\n" + r.stderr[-800:])


def _git(*args, timeout=120):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")   # jamais de demande de mot de passe
    return subprocess.run(["git", "-C", ROOT, *args], capture_output=True, text=True,
                          timeout=timeout, env=env)


def code_behind():
    """Nombre de nouvelles versions de Vigie publiées sur son dépôt (0 si installé autrement)."""
    if not os.path.isdir(os.path.join(ROOT, ".git")):
        return 0
    try:
        if _git("fetch", "--quiet").returncode != 0:
            return 0
        r = _git("rev-list", "--count", "HEAD..@{u}")
        return int(r.stdout.strip() or 0) if r.returncode == 0 else 0
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 0


def blocklist_stale():
    try:
        return time.time() - os.path.getmtime(BLOCKLIST_FILE) > BLOCKLIST_MAX_AGE
    except OSError:
        return True  # jamais téléchargée


def check():
    """Renvoie {"code": n, "paquets": [(nom, ancienne, nouvelle)], "liste": bool}.
    Lève une erreur si hors ligne."""
    code = code_behind()
    _ensure_pip()
    r = _pip("install", "--upgrade", "--dry-run", "--quiet", "--report", "-", "-r", REQUIREMENTS,
             timeout=300)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip().splitlines()[-1] if r.stderr.strip() else "échec de pip")
    report = json.loads(r.stdout or "{}")
    from importlib.metadata import PackageNotFoundError, version
    found = []
    for item in report.get("install", []):
        meta = item.get("metadata", {})
        name, new = meta.get("name", "?"), meta.get("version", "?")
        try:
            old = version(name)
        except PackageNotFoundError:
            old = "—"
        if old != new:
            found.append((name, old, new))
    return {"code": code, "paquets": found, "liste": blocklist_stale()}


def describe(result):
    lines = []
    if result.get("code"):
        lines.append(f"• Vigie : nouvelle version ({result['code']} modification(s))")
    for name, old, new in result.get("paquets", []):
        lines.append(f"• {NAMES.get(name.lower(), name)} : {name} {old} → {new}")
    if result.get("liste"):
        lines.append("• liste de blocage des traqueurs : à rafraîchir")
    return "\n".join(lines)


def available(result):
    return bool(result and (result.get("code") or result.get("paquets") or result.get("liste")))


def apply(result):
    """Installe les mises à jour. Renvoie un texte de compte rendu ; lève une erreur en cas d'échec."""
    done = []
    if result.get("code"):
        r = _git("pull", "--ff-only", "--quiet")
        if r.returncode != 0:
            raise RuntimeError("La mise à jour de Vigie a échoué "
                               "(fichiers modifiés à la main ?) :\n" + r.stderr[-1000:])
        done.append("Vigie mis à jour")
        # la nouvelle version peut demander d'autres composants
        result = dict(result, paquets=result.get("paquets") or [("dépendances", "", "")])
    if result.get("paquets"):
        _ensure_pip()
        r = _pip("install", "--upgrade", "--quiet", "-r", REQUIREMENTS)
        if r.returncode != 0:
            raise RuntimeError("La mise à jour du moteur a échoué :\n" + r.stderr[-1500:])
        done.append("moteur et traduction mis à jour")
    try:  # la liste de blocage est rafraîchie à chaque mise à jour
        n = blocage.download()
        done.append(f"liste de blocage : {n:,} domaines".replace(",", " "))
    except Exception as exc:  # le reste de la mise à jour reste valable
        done.append(f"liste de blocage non téléchargée ({exc})")
    return " ; ".join(done)
