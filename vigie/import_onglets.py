"""Import des onglets ouverts dans les autres navigateurs (Chrome, Chromium, Brave, Edge, Firefox).

Lecture seule, sans rien envoyer sur internet : Vigie lit les fichiers de session que ces navigateurs
tiennent à jour sur le disque (onglets ouverts en ce moment, ou à leur dernière fermeture).
"""

import glob
import hashlib
import json
import os
import struct
from dataclasses import dataclass
from urllib.parse import urlsplit


@dataclass(frozen=True)
class OngletImporte:
    url: str
    titre: str


@dataclass(frozen=True)
class Source:
    nom: str                 # « Chrome », « Firefox », « Chrome (Travail) »…
    onglets: tuple


def trouver_tout():
    """Toutes les sources trouvées sur cet ordinateur qui contiennent au moins un onglet web."""
    sources = []
    for nom, dossier in _dossiers_chromium():
        try:
            sources.extend(_chromium(nom, dossier))
        except Exception:
            pass
    try:
        sources.extend(_firefox())
    except Exception:
        pass
    return [s for s in sources if s.onglets]


def cles_sites(sources):
    """Empreintes hachées (les adresses ne sont pas conservées) des sites ouverts, par navigateur.
    Elles servent à ne reproposer l'import à l'ouverture que si de nouveaux sites sont apparus."""
    cles = set()
    for s in sources:
        for o in s.onglets:
            hote = (urlsplit(o.url).hostname or "").lower()
            if hote:
                cles.add(hashlib.sha256(f"{s.nom}|{hote}".encode()).hexdigest()[:12])
    return cles


_PARAMETRES_BRUIT = {
    "hl", "lang", "locale", "ref", "ref_src", "source", "feature", "si", "fbclid", "gclid", "dclid", "msclkid",
    "igshid", "mc_cid", "mc_eid", "_ga", "checkpoint_src", "should_open_composer", "wp_discovery_redirect",
}


def cle_meme_onglet(url):
    """Clé de comparaison d'une adresse, pour reconnaître un onglet déjà ouvert dans Vigie :
    sans le fragment (#…), sans « / » final, hôte en minuscules et sans « www. ».
    Les paramètres de langue et de suivi (hl, utm_…, fbclid…) sont ignorés, les autres gardés et triés.
    La page d'accueil d'un site (chemin « / ») est comparée sans aucun paramètre."""
    if not url:
        return None
    try:
        u = urlsplit(url)
        port = u.port
    except ValueError:
        return None
    if u.scheme not in ("http", "https") or not u.hostname:
        return None
    hote = u.hostname.lower()
    if hote.startswith("www."):
        hote = hote[4:]
    chemin = u.path.rstrip("/")
    requete = ""
    if chemin and u.query:
        gardes = sorted(p for p in u.query.split("&") if p and not _bruit(p.split("=")[0]))
        if gardes:
            requete = "?" + "&".join(gardes)
    defaut = port is None or (u.scheme, port) in (("http", 80), ("https", 443))
    return hote + ("" if defaut else f":{port}") + chemin + requete


def _bruit(nom):
    nom = nom.lower()
    return nom in _PARAMETRES_BRUIT or nom.startswith("utm_")


def _web(url):
    return url.lower().startswith(("https://", "http://"))


def _nettoyer(onglets):
    vus, res = set(), []
    for o in onglets:
        if _web(o.url) and o.url not in vus:
            vus.add(o.url)
            res.append(OngletImporte(o.url, (o.titre or "").strip() or o.url))
    return tuple(res)


def _lire(chemin):
    # Python ouvre les fichiers en partage lecture/écriture/suppression sous Windows :
    # la lecture fonctionne même quand le navigateur est en train de l'écrire.
    with open(chemin, "rb") as fh:
        return fh.read()


# ───────────────────────── Chrome et dérivés ─────────────────────────

def _dossiers_chromium():
    """(nom affiché, dossier « User Data ») de chaque navigateur Chromium installé."""
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA") or os.path.expanduser(r"~\AppData\Local")
        candidats = [
            ("Chrome", os.path.join(local, "Google", "Chrome", "User Data")),
            ("Chromium", os.path.join(local, "Chromium", "User Data")),
            ("Brave", os.path.join(local, "BraveSoftware", "Brave-Browser", "User Data")),
            ("Edge", os.path.join(local, "Microsoft", "Edge", "User Data")),
        ]
    else:
        conf = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
        home = os.path.expanduser("~")
        candidats = [
            ("Chrome", os.path.join(conf, "google-chrome")),
            ("Chrome", os.path.join(home, ".var/app/com.google.Chrome/config/google-chrome")),
            ("Chromium", os.path.join(conf, "chromium")),
            ("Chromium", os.path.join(home, "snap/chromium/common/chromium")),
            ("Chromium", os.path.join(home, ".var/app/org.chromium.Chromium/config/chromium")),
            ("Brave", os.path.join(conf, "BraveSoftware/Brave-Browser")),
            ("Brave", os.path.join(home, ".var/app/com.brave.Browser/config/BraveSoftware/Brave-Browser")),
            ("Edge", os.path.join(conf, "microsoft-edge")),
        ]
    return [(n, d) for n, d in candidats if os.path.isdir(d)]


def _chromium(nom, dossier):
    noms = _noms_profils(dossier)
    profils = sorted((d for d in glob.glob(os.path.join(dossier, "*"))
                      if os.path.isdir(os.path.join(d, "Sessions"))),
                     key=lambda d: "" if os.path.basename(d) == "Default" else os.path.basename(d).lower())
    for d in profils:
        fichiers = glob.glob(os.path.join(d, "Sessions", "Session_*"))
        if not fichiers:
            continue
        fichier = max(fichiers, key=os.path.getmtime)
        try:
            onglets = _nettoyer(lire_session_chromium(_lire(fichier)))
        except Exception:
            continue
        ident = os.path.basename(d)
        affiche = f"{nom} ({noms[ident]})" if len(profils) > 1 and ident in noms else nom
        yield Source(affiche, onglets)


def _noms_profils(dossier):
    try:
        info = json.loads(_lire(os.path.join(dossier, "Local State")))["profile"]["info_cache"]
        return {k: v["name"] for k, v in info.items() if v.get("name")}
    except Exception:
        return {}


# Format « SNSS » : en-tête "SNSS" + version (int32), puis une suite de commandes
# [taille uint16][identifiant uint8][données (taille − 1 octets)].
_SET_TAB_WINDOW, _SET_TAB_INDEX, _UPDATE_NAV, _SET_SELECTED_NAV, _TAB_CLOSED, _WINDOW_CLOSED = 0, 2, 6, 7, 16, 17


def lire_session_chromium(data):
    if len(data) < 8 or data[:4] != b"SNSS":
        return []
    navs, choisi, fenetre, ordre = {}, {}, {}, {}
    onglets_fermes, fenetres_fermees = set(), set()
    pos = 8
    while pos + 2 <= len(data):
        (taille,) = struct.unpack_from("<H", data, pos)
        pos += 2
        if taille == 0 or pos + taille > len(data):
            break
        ident = data[pos]
        p = data[pos + 1:pos + taille]
        pos += taille
        try:
            if ident == _UPDATE_NAV:
                r = _Pickle(p)
                onglet, index = r.int(), r.int()
                url, titre = r.chaine(), r.chaine16()
                navs.setdefault(onglet, {})[index] = OngletImporte(url, titre)
            elif ident == _SET_SELECTED_NAV and len(p) >= 8:
                a, b = struct.unpack_from("<ii", p)
                choisi[a] = b
            elif ident == _SET_TAB_WINDOW and len(p) >= 8:
                w, t = struct.unpack_from("<ii", p)
                fenetre[t] = w
            elif ident == _SET_TAB_INDEX and len(p) >= 8:
                t, i = struct.unpack_from("<ii", p)
                ordre[t] = i
            elif ident == _TAB_CLOSED and len(p) >= 4:
                onglets_fermes.add(struct.unpack_from("<i", p)[0])
            elif ident == _WINDOW_CLOSED and len(p) >= 4:
                fenetres_fermees.add(struct.unpack_from("<i", p)[0])
        except Exception:
            pass   # commande illisible : on passe à la suivante

    gardes = [t for t in navs if t not in onglets_fermes and fenetre.get(t) not in fenetres_fermees]
    gardes.sort(key=lambda t: (fenetre.get(t, 0), ordre.get(t, 2 ** 31)))
    res = []
    for t in gardes:
        historique = navs[t]
        res.append(historique.get(choisi.get(t), historique[max(historique)]))
    return res


class _Pickle:
    """Lecture d'un « Pickle » Chromium : taille (uint32) puis champs alignés sur 4 octets."""

    def __init__(self, data):
        self.d, self.p = data, 4

    def int(self):
        (v,) = struct.unpack_from("<i", self.d, self.p)
        self.p += 4
        return v

    def chaine(self):
        n = self.int()
        v = bytes(self.d[self.p:self.p + n]).decode("utf-8", "replace")
        self.p += (n + 3) & ~3
        return v

    def chaine16(self):
        n = self.int() * 2
        v = bytes(self.d[self.p:self.p + n]).decode("utf-16-le", "replace")
        self.p += (n + 3) & ~3
        return v


# ───────────────────────── Firefox ─────────────────────────

def _racines_firefox():
    if os.name == "nt":
        roaming = os.environ.get("APPDATA") or os.path.expanduser(r"~\AppData\Roaming")
        return [os.path.join(roaming, "Mozilla", "Firefox", "Profiles")]
    home = os.path.expanduser("~")
    conf = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    return [os.path.join(home, ".mozilla/firefox"),
            os.path.join(conf, "mozilla/firefox"),
            os.path.join(home, "snap/firefox/common/.mozilla/firefox"),
            os.path.join(home, ".var/app/org.mozilla.firefox/.mozilla/firefox")]


def _firefox():
    # Pendant que Firefox tourne, l'état à jour est dans recovery.jsonlz4 ;
    # à la fermeture, Firefox écrit sessionstore.jsonlz4. On prend le plus récent.
    fichiers = []
    for racine in _racines_firefox():
        for profil in glob.glob(os.path.join(racine, "*")):
            for f in (os.path.join(profil, "sessionstore-backups", "recovery.jsonlz4"),
                      os.path.join(profil, "sessionstore.jsonlz4")):
                if os.path.isfile(f):
                    fichiers.append(f)
    for f in sorted(fichiers, key=os.path.getmtime, reverse=True):
        try:
            onglets = _nettoyer(lire_session_firefox(_lire(f)))
        except Exception:
            continue
        if onglets:
            yield Source("Firefox", onglets)
            return   # un seul profil : celui utilisé le plus récemment


def lire_session_firefox(data):
    session = json.loads(decompresser_mozlz4(data))
    res = []
    for fen in session.get("windows", []):
        for onglet in fen.get("tabs", []):
            entrees = onglet.get("entries") or []
            if not entrees:
                continue
            index = onglet.get("index") if isinstance(onglet.get("index"), int) else len(entrees)
            e = entrees[min(max(index - 1, 0), len(entrees) - 1)]
            res.append(OngletImporte(e.get("url") or "", e.get("title") or ""))
    return res


def decompresser_mozlz4(src):
    """Format « mozLz40 » de Firefox : en-tête de 8 octets, taille décompressée (uint32), puis un bloc LZ4."""
    if len(src) < 12 or src[:8] != b"mozLz40\0":
        raise ValueError("pas un fichier mozLz4")
    (taille,) = struct.unpack_from("<I", src, 8)
    if taille > 512 * 1024 * 1024:
        raise ValueError("taille invalide")
    dst = bytearray()
    ip, n = 12, len(src)
    while ip < n:
        jeton = src[ip]
        ip += 1
        lit = jeton >> 4
        if lit == 15:
            while True:
                b = src[ip]
                ip += 1
                lit += b
                if b != 255:
                    break
        dst += src[ip:ip + lit]
        ip += lit
        if ip >= n:
            break   # la dernière séquence ne contient que des littéraux
        decalage = src[ip] | (src[ip + 1] << 8)
        ip += 2
        if decalage == 0 or decalage > len(dst):
            raise ValueError("bloc LZ4 invalide")
        lg = jeton & 15
        if lg == 15:
            while True:
                b = src[ip]
                ip += 1
                lg += b
                if b != 255:
                    break
        lg += 4
        debut = len(dst) - decalage
        if decalage >= lg:
            dst += dst[debut:debut + lg]
        else:   # chevauchement : le motif se répète
            motif = dst[debut:]
            dst += (motif * (lg // decalage + 1))[:lg]
    return bytes(dst)
