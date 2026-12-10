"""Traduction anglais → français entièrement sur l'ordinateur.

Modèle OPUS-MT (Helsinki-NLP, licence CC-BY 4.0) empaqueté par Argos Translate,
exécuté avec CTranslate2. Le modèle est téléchargé une seule fois ; ensuite,
aucun texte ne quitte l'ordinateur."""

import hashlib
import os
import re
import shutil
import tempfile
import threading
import urllib.request
import zipfile

from .reglages import MODELS_DIR

MODEL_URL = "https://argos-net.com/v1/translate-en_fr-1_9.argosmodel"
MODEL_SHA256 = "3a65ed83364f4e7b06e30f9dd823db1934899ed3ce839e63f46dc7b09dc797b4"
MODEL_SIZE_MB = 65
MODEL_DIR = os.path.join(MODELS_DIR, "en_fr")

EN_WORDS = {"the", "and", "of", "to", "is", "in", "that", "for", "with", "on", "are", "this", "you",
            "it", "was", "be", "as", "your", "have", "from", "by", "not", "or", "can", "will", "what",
            "how", "all", "more", "about"}
FR_WORDS = {"le", "la", "les", "et", "des", "du", "est", "une", "pour", "dans", "que", "qui", "sur",
            "pas", "vous", "avec", "au", "ce", "sont", "par", "plus", "nous", "aux", "mais", "ou",
            "votre", "cette", "être"}


def looks_english(lang, sample):
    """La page est-elle en anglais ? (attribut lang + mots courants du texte visible)"""
    lang = (lang or "").strip().lower()
    if lang.startswith("fr"):
        return False
    en = fr = 0
    for w in re.split(r"[\s,.;:!?()\"']+", sample.lower()):
        if w in EN_WORDS:
            en += 1
        elif w in FR_WORDS:
            fr += 1
    if lang.startswith("en"):
        return en >= fr or (en >= 10 and en > fr / 2)
    return en >= 15 and en > 2 * fr


def model_installed():
    return os.path.exists(os.path.join(MODEL_DIR, "model", "model.bin")) and \
        os.path.exists(os.path.join(MODEL_DIR, "sentencepiece.model"))


MAX_DOWNLOAD = 150 * 1024 * 1024   # le modèle fait 65 Mo


def install_model(progress=None, cancelled=lambda: False):
    """Télécharge le modèle, vérifie son empreinte SHA-256 et l'installe."""
    os.makedirs(MODELS_DIR, exist_ok=True)
    tmpdir = tempfile.mkdtemp(prefix="vigie-modele-", dir=MODELS_DIR)
    try:
        archive = os.path.join(tmpdir, "modele.zip")
        req = urllib.request.Request(MODEL_URL, headers={"User-Agent": "Vigie/1.0"})
        sha = hashlib.sha256()
        with urllib.request.urlopen(req, timeout=60) as resp, open(archive, "wb") as fh:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            while True:
                if cancelled():
                    raise InterruptedError("Téléchargement annulé.")
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                fh.write(chunk)
                sha.update(chunk)
                done += len(chunk)
                if done > MAX_DOWNLOAD:
                    raise ValueError("Le fichier reçu est anormalement gros : téléchargement arrêté.")
                if progress:
                    progress(done, total)
        if sha.hexdigest() != MODEL_SHA256:
            raise ValueError("Le fichier reçu ne correspond pas au modèle attendu "
                             "(empreinte différente) : il a été supprimé.")
        with zipfile.ZipFile(archive) as z:
            for name in z.namelist():  # protection contre les chemins piégés
                if name.startswith("/") or ".." in name.split("/"):
                    raise ValueError("Archive de modèle invalide.")
            z.extractall(tmpdir)
        src = next(os.path.join(tmpdir, d) for d in os.listdir(tmpdir)
                   if os.path.isdir(os.path.join(tmpdir, d)))
        if os.path.exists(MODEL_DIR):
            shutil.rmtree(MODEL_DIR)
        shutil.move(src, MODEL_DIR)
        shutil.rmtree(os.path.join(MODEL_DIR, "stanza"), ignore_errors=True)  # inutile ici
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


_SENT_SPLIT = re.compile(r"(?<=[.!?…])\s+(?=[\"“'(\[]?[A-Z0-9])")
_WORD = re.compile(r"[^\W\d_]{2}", re.UNICODE)


class Translator:
    """Moteur de traduction (chargé à la première utilisation)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._tr = None
        self._sp = None
        self.cache = {}

    def _load(self):
        if self._tr is None:
            import ctranslate2
            import sentencepiece as spm
            threads = max(1, min(4, (os.cpu_count() or 2) - 1))
            self._sp = spm.SentencePieceProcessor(
                model_file=os.path.join(MODEL_DIR, "sentencepiece.model"))
            self._tr = ctranslate2.Translator(os.path.join(MODEL_DIR, "model"), device="cpu",
                                              inter_threads=1, intra_threads=threads)

    def translate(self, texts):
        """Traduit une liste de textes ; garde les espaces de début et de fin."""
        with self._lock:
            self._load()
            out = [None] * len(texts)
            pending, where = [], []          # phrases à traduire, (index texte, rang)
            pieces = []
            for i, text in enumerate(texts):
                core = text.strip()
                if not core or not _WORD.search(core):
                    out[i] = text
                    pieces.append(None)
                    continue
                sents = [s for s in _SENT_SPLIT.split(core) if s]
                pieces.append(sents)
                for j, s in enumerate(sents):
                    if s not in self.cache:
                        pending.append(s)
                        where.append((i, j))
            uniq = list(dict.fromkeys(pending))
            for k in range(0, len(uniq), 32):
                batch = uniq[k:k + 32]
                toks = [self._sp.encode(s, out_type=str)[:400] for s in batch]
                res = self._tr.translate_batch(toks, beam_size=2, max_decoding_length=512)
                for s, r in zip(batch, res):
                    self.cache[s] = "".join(r.hypotheses[0]).replace("\u2581", " ").strip()
            for i, sents in enumerate(pieces):
                if sents is None:
                    continue
                text = texts[i]
                lead = text[:len(text) - len(text.lstrip())]
                trail = text[len(text.rstrip()):]
                out[i] = lead + " ".join(self.cache.get(s, s) for s in sents) + trail
            if len(self.cache) > 20000:
                self.cache.clear()
            return out
