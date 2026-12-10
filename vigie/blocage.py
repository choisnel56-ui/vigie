"""Blocage des traqueurs et publicités, signal GPC, publicités YouTube."""

import os
import urllib.request

from PySide6.QtWebEngineCore import QWebEngineUrlRequestInterceptor

from . import compat
from .reglages import BLOCKLIST_FILE, DATA_DIR

REMOTE_URL = "https://raw.githubusercontent.com/StevenBlack/hosts/master/hosts"

BUILT_IN = {
    # Publicité
    "doubleclick.net", "googlesyndication.com", "googleadservices.com", "googletagservices.com",
    "adservice.google.com", "amazon-adsystem.com", "adnxs.com", "adsrvr.org", "rubiconproject.com",
    "pubmatic.com", "openx.net", "casalemedia.com", "criteo.com", "criteo.net", "taboola.com",
    "outbrain.com", "smartadserver.com", "teads.tv", "adform.net", "media.net", "bidswitch.net",
    "yieldmo.com", "advertising.com", "2mdn.net", "moatads.com", "adsafeprotected.com",
    "doubleverify.com", "ads-twitter.com", "ads.linkedin.com", "ads.tiktok.com",
    # Mesure d'audience et pistage
    "google-analytics.com", "googletagmanager.com", "analytics.google.com", "scorecardresearch.com",
    "quantserve.com", "hotjar.com", "hotjar.io", "mouseflow.com", "crazyegg.com", "clarity.ms",
    "bat.bing.com", "mc.yandex.ru", "analytics.tiktok.com", "connect.facebook.net", "pixel.facebook.com",
    "api.segment.io", "cdn.segment.com", "api.amplitude.com", "cdn.amplitude.com", "api-js.mixpanel.com",
    "cdn.mxpnl.com", "rs.fullstory.com", "edge.fullstory.com", "bam.nr-data.net", "js-agent.newrelic.com",
    "demdex.net", "omtrdc.net", "everesttech.net", "bluekai.com", "krxd.net", "rlcdn.com",
    "chartbeat.com", "chartbeat.net", "xiti.com", "ati-host.net", "smartocto.com",
}

# Adresses servant uniquement aux publicités YouTube et à leur mesure.
YOUTUBE_AD_PATHS = (
    "/pagead/", "/api/stats/ads", "/ptracking", "/get_midroll_info", "/pcs/activeview",
    "/youtubei/v1/player/ad_break", "/api/stats/atr", "/generate_204?ad",
)

# Domaines de second niveau « composés » (exemple.co.uk, exemple.gouv.fr…)
_SECOND_LEVEL = {"co", "com", "net", "org", "gov", "gouv", "ac", "edu", "asso", "nom", "ne", "or"}

_domains = set(BUILT_IN)


def parse(lines):
    """Format hosts (« 0.0.0.0 domaine ») ou un domaine par ligne."""
    out = set()
    for line in lines:
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        host = parts[1] if len(parts) >= 2 and parts[0] in ("0.0.0.0", "127.0.0.1", "::", "::1") else parts[0]
        host = host.lower().rstrip(".")
        if "." in host and host not in ("localhost", "localhost.localdomain", "local", "broadcasthost",
                                        "0.0.0.0", "ip6-localhost", "ip6-loopback"):
            out.add(host)
    return out


def load():
    global _domains
    try:
        with open(BLOCKLIST_FILE, encoding="utf-8", errors="replace") as fh:
            parsed = parse(fh)
        if parsed:
            _domains = parsed | BUILT_IN
    except OSError:
        pass


def count():
    return len(_domains)


def is_blocked(host):
    """Vrai si l'hôte ou l'un de ses domaines parents est dans la liste."""
    h = host.lower().rstrip(".")
    domains = _domains
    while True:
        if h in domains:
            return True
        dot = h.find(".")
        if dot < 0:
            return False
        h = h[dot + 1:]
        if "." not in h:  # ne jamais bloquer un domaine de premier niveau seul
            return False


MAX_DOWNLOAD = 40 * 1024 * 1024   # la liste fait environ 4 Mo


def download():
    """Télécharge la liste complète (~150 000 domaines). Renvoie le nombre de domaines."""
    global _domains
    req = urllib.request.Request(REMOTE_URL, headers={"User-Agent": "Vigie/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read(MAX_DOWNLOAD + 1)
    if len(data) > MAX_DOWNLOAD:
        raise ValueError("La liste reçue est anormalement grosse.")
    text = data.decode("utf-8", "replace")
    parsed = parse(text.splitlines())
    if len(parsed) < 1000:
        raise ValueError("La liste reçue semble incomplète.")
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = BLOCKLIST_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, BLOCKLIST_FILE)
    _domains = parsed | BUILT_IN
    return len(_domains)


def site_of(host):
    """Domaine « enregistrable » approximatif : exemple.fr, exemple.co.uk."""
    labels = host.lower().rstrip(".").split(".")
    if len(labels) >= 3 and labels[-2] in _SECOND_LEVEL and len(labels[-1]) == 2:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def is_youtube_ad(host, path_and_query):
    host = host.lower()
    if not (host.endswith("youtube.com") or host.endswith("googlevideo.com")
            or host.endswith("doubleclick.net") or host.endswith("youtube-nocookie.com")):
        return False
    return any(p in path_and_query for p in YOUTUBE_AD_PATHS)


class Interceptor(QWebEngineUrlRequestInterceptor):
    """Un intercepteur par onglet : compte ce qui est bloqué sur la page."""

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.blocked = 0

    def interceptRequest(self, info):
        url = info.requestUrl()
        scheme = url.scheme()
        if scheme not in ("http", "https", "ws", "wss"):
            return
        s = self.settings
        if s.send_gpc:
            info.setHttpHeader(b"Sec-GPC", b"1")
        host = url.host()
        if not host:
            return
        if compat.is_google_login(host):
            # Google refuse les moteurs « intégrés » : identité Firefox sur sa page de connexion.
            info.setHttpHeader(b"User-Agent", compat.firefox_ua().encode())
            for h in (b"Sec-CH-UA", b"Sec-CH-UA-Mobile", b"Sec-CH-UA-Platform"):
                info.setHttpHeader(h, b"")
        if s.block_youtube_ads:
            pq = url.path() + ("?" + url.query() if url.hasQuery() else "")
            if is_youtube_ad(host, pq):
                info.block(True)
                self.blocked += 1
                return
        if s.block_trackers and is_blocked(host):
            first = info.firstPartyUrl().host()
            # On ne bloque jamais le site que l'on visite lui-même (ni ses sous-domaines).
            if first and site_of(first) == site_of(host):
                return
            info.block(True)
            self.blocked += 1
