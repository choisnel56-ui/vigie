"""Mots de passe retenus par Vigie (seulement si l'utilisateur l'a demandé).

Qt WebEngine n'a pas de gestionnaire de mots de passe : Vigie a le sien, volontairement simple.
- Rangement chiffré, lié à la session de l'utilisateur :
  Windows : un fichier chiffré par DPAPI (comme Chrome et Edge) ;
  Linux : le trousseau du bureau (GNOME Keyring, KWallet…) via le Secret Service.
  S'il n'y a pas de trousseau, rien n'est enregistré : jamais de mot de passe en clair sur le disque.
- Rangé hors du profil web : l'effacement des données à la fermeture ne le touche pas.
- Jamais dans un onglet privé, seulement sur les pages en HTTPS (ou sur cet ordinateur),
  et seulement pour le site exact (schéma, nom et port) où il a été saisi.
"""

import json
import os
import time
from urllib.parse import urlsplit

from .reglages import CONFIG_DIR

FICHIER_WINDOWS = os.path.join(CONFIG_DIR, "mots-de-passe.dat")
SERVICE_LINUX = "Vigie"
COMPTE_LINUX = "mots-de-passe"
if os.environ.get("VIGIE_DOSSIER_TEST"):
    COMPTE_LINUX += "-essai"
HOTES_LOCAUX = {"localhost", "127.0.0.1", "::1"}


def origine(url):
    """« https://exemple.fr » (avec le port s'il n'est pas celui par défaut), ou None si la page
    n'est pas éligible : seulement HTTPS, ou HTTP sur cet ordinateur."""
    try:
        u = urlsplit(url)
        port = u.port
    except ValueError:
        return None
    hote = (u.hostname or "").lower()
    if not hote or u.scheme not in ("https", "http"):
        return None
    if u.scheme == "http" and hote not in HOTES_LOCAUX:
        return None
    defaut = port is None or (u.scheme, port) in (("http", 80), ("https", 443))
    return f"{u.scheme}://{hote}" + ("" if defaut else f":{port}")


def nom_site(orig):
    hote = urlsplit(orig).hostname or orig
    return hote.removeprefix("www.")


# ───────────────────────── Rangement chiffré ─────────────────────────

class _Dpapi:
    """Windows : fichier chiffré par DPAPI, lisible seulement par ce compte Windows sur ce PC."""
    nom = "chiffré par Windows, lié à votre session"

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        class Blob(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

        self._ct, self._Blob = ctypes, Blob
        self._crypt = ctypes.windll.crypt32
        self._kernel = ctypes.windll.kernel32
        self._entropie = b"Vigie mots de passe"

    def _blob(self, data):
        buf = self._ct.create_string_buffer(data, len(data))
        return self._Blob(len(data), self._ct.cast(buf, self._ct.POINTER(self._ct.c_char))), buf

    def _appel(self, fonction, data):
        entree, _b1 = self._blob(data)
        entropie, _b2 = self._blob(self._entropie)
        sortie = self._Blob()
        # CRYPTPROTECT_UI_FORBIDDEN = 1 : jamais de fenêtre système
        if not fonction(self._ct.byref(entree), None, self._ct.byref(entropie), None, None, 1,
                        self._ct.byref(sortie)):
            raise OSError("DPAPI a refusé l'opération")
        try:
            return self._ct.string_at(sortie.pbData, sortie.cbData)
        finally:
            self._kernel.LocalFree(sortie.pbData)

    def disponible(self):
        return True, ""

    def lire(self):
        try:
            with open(FICHIER_WINDOWS, "rb") as fh:
                donnees = fh.read()
        except FileNotFoundError:
            return None
        return self._appel(self._crypt.CryptUnprotectData, donnees).decode("utf-8")

    def ecrire(self, texte):
        chiffre = self._appel(self._crypt.CryptProtectData, texte.encode("utf-8"))
        os.makedirs(CONFIG_DIR, exist_ok=True)
        tmp = FICHIER_WINDOWS + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(chiffre)
        os.replace(tmp, FICHIER_WINDOWS)


class _Trousseau:
    """Linux : le trousseau du bureau (Secret Service : GNOME Keyring, KWallet…)."""
    nom = "dans le trousseau de votre session"

    def __init__(self):
        self._kr = None
        self._raison = ""
        try:
            import keyring
            from keyring.backends import fail, null
            kr = keyring.get_keyring()
            if isinstance(kr, (fail.Keyring, null.Keyring)) or "fail" in type(kr).__module__:
                self._raison = ("aucun trousseau n'est disponible sur cette session "
                                "(installez par exemple gnome-keyring ou KWallet)")
            else:
                self._kr = kr
        except Exception as e:
            self._raison = f"le module de trousseau n'a pas pu être chargé ({e.__class__.__name__})"

    def disponible(self):
        return self._kr is not None, self._raison

    def lire(self):
        return self._kr.get_password(SERVICE_LINUX, COMPTE_LINUX)

    def ecrire(self, texte):
        self._kr.set_password(SERVICE_LINUX, COMPTE_LINUX, texte)


class Coffre:
    def __init__(self):
        self._rangement = _Dpapi() if os.name == "nt" else _Trousseau()
        self._liste = None

    @property
    def description(self):
        return self._rangement.nom

    def disponible(self):
        return self._rangement.disponible()

    def _charger(self):
        if self._liste is None:
            texte = self._rangement.lire()
            data = json.loads(texte) if texte else {}
            self._liste = [e for e in data.get("identifiants", []) if isinstance(e, dict)]
        return self._liste

    def _sauver(self):
        self._rangement.ecrire(json.dumps({"version": 1, "identifiants": self._liste}, ensure_ascii=False))

    def chercher(self, orig):
        """Identifiants de ce site, le plus récemment utilisé d'abord."""
        res = [e for e in self._charger() if e.get("origine") == orig]
        return sorted(res, key=lambda e: e.get("utilise", 0), reverse=True)

    def existant(self, orig, utilisateur):
        return next((e for e in self._charger()
                     if e.get("origine") == orig and e.get("utilisateur") == utilisateur), None)

    def enregistrer(self, orig, utilisateur, mot_de_passe):
        maintenant = time.time()
        e = self.existant(orig, utilisateur)
        if e is None:
            self._charger().append({"origine": orig, "utilisateur": utilisateur, "mot_de_passe": mot_de_passe,
                                    "cree": maintenant, "utilise": maintenant})
        else:
            e["mot_de_passe"], e["utilise"] = mot_de_passe, maintenant
        self._sauver()

    def marquer_utilise(self, orig, utilisateur):
        e = self.existant(orig, utilisateur)
        if e is not None:
            e["utilise"] = time.time()
            self._sauver()

    def lister(self):
        return sorted(((e["origine"], e.get("utilisateur", "")) for e in self._charger()),
                      key=lambda t: (nom_site(t[0]), t[1].lower()))

    def supprimer(self, orig, utilisateur):
        self._liste = [e for e in self._charger()
                       if not (e.get("origine") == orig and e.get("utilisateur") == utilisateur)]
        self._sauver()

    def tout_supprimer(self):
        self._liste = []
        self._sauver()
