"""Mises à jour de Vigie : moteur web (Chromium via PySide6), traduction, liste de blocage.

Deux façons d'être installé, deux façons de se mettre à jour :
- depuis les sources (Linux) : le code par Git, les composants par pip (pypi.org), en mode
  « essai à blanc » pour la vérification ;
- programme Windows (Vigie.exe) : nouvelle version publiée dans les « Releases » du dépôt GitHub,
  téléchargée, vérifiée (empreinte SHA-256) puis installée en silence.
Rien n'est installé tant que l'utilisateur n'a pas cliqué sur le bouton.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

from . import __version__, blocage
from .reglages import BLOCKLIST_FILE

FROZEN = getattr(sys, "frozen", False)      # programme Windows fabriqué par PyInstaller
REPO = "choisnel56-ui/vigie"
MAX_INSTALLER = 600 * 1024 * 1024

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


def _vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3]) or (0,)


def check_release():
    """Dernière version publiée sur GitHub si elle est plus récente, sinon None.
    None aussi si le dépôt n'est pas public ou si le fichier n'a pas d'empreinte vérifiable."""
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                                 headers={"User-Agent": "Vigie", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read(2 * 1024 * 1024))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:      # dépôt privé ou aucune version publiée
            return None
        raise
    tag = data.get("tag_name", "")
    if _vtuple(tag) <= _vtuple(__version__):
        return None
    for asset in data.get("assets", []):
        name, url = asset.get("name", ""), asset.get("browser_download_url", "")
        digest = asset.get("digest") or ""
        if (name.startswith("Vigie-Installation-") and name.endswith(".exe")
                and digest.startswith("sha256:") and url.startswith(f"https://github.com/{REPO}/")):
            return {"version": tag.lstrip("vV"), "nom": name, "url": url,
                    "sha256": digest[7:].lower(), "taille": asset.get("size", 0)}
    return None


def download_installer(rel, progress=None):
    """Télécharge l'installateur et vérifie son empreinte SHA-256. Renvoie son chemin."""
    if rel.get("taille", 0) > MAX_INSTALLER:
        raise ValueError("Le fichier annoncé est anormalement gros.")
    folder = os.path.join(tempfile.gettempdir(), "Vigie-mise-a-jour")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, os.path.basename(rel["nom"]))
    sha, done = hashlib.sha256(), 0
    req = urllib.request.Request(rel["url"], headers={"User-Agent": "Vigie"})
    with urllib.request.urlopen(req, timeout=60) as resp, open(path, "wb") as fh:
        while chunk := resp.read(256 * 1024):
            done += len(chunk)
            if done > MAX_INSTALLER:
                raise ValueError("Le fichier reçu est anormalement gros.")
            sha.update(chunk)
            fh.write(chunk)
            if progress and rel.get("taille"):
                progress(done, rel["taille"])
    if sha.hexdigest() != rel["sha256"]:
        os.remove(path)
        raise ValueError("Le fichier reçu ne correspond pas à la version publiée "
                         "(empreinte différente) : il a été supprimé.")
    return path


def run_installer(path):
    """Installation silencieuse ; l'installateur rouvre Vigie à la fin."""
    subprocess.Popen([path, "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS", "/RELANCER"])


def check():
    """Renvoie {"code": n, "paquets": [(nom, ancienne, nouvelle)], "liste": bool, "version": dict|None}.
    Lève une erreur si hors ligne."""
    if FROZEN:
        return {"code": 0, "paquets": [], "liste": blocklist_stale(), "version": check_release()}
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
    if result.get("version"):
        lines.append(f"• Vigie : {__version__} → {result['version']['version']}")
    if result.get("code"):
        lines.append(f"• Vigie : nouvelle version ({result['code']} modification(s))")
    for name, old, new in result.get("paquets", []):
        lines.append(f"• {NAMES.get(name.lower(), name)} : {name} {old} → {new}")
    if result.get("liste"):
        lines.append("• liste de blocage des traqueurs : à rafraîchir")
    return "\n".join(lines)


def available(result):
    return bool(result and (result.get("version") or result.get("code") or result.get("paquets")
                            or result.get("liste")))


def apply(result):
    """Installe les mises à jour. Renvoie un texte de compte rendu ; lève une erreur en cas d'échec.
    Pour le programme Windows, télécharge l'installateur dans result["installateur"] : c'est la
    fenêtre qui le lance, juste avant de se fermer."""
    done = []
    if result.get("version"):
        result["installateur"] = download_installer(result["version"])
        done.append(f"Vigie {result['version']['version']} téléchargé et vérifié")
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
