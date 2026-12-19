"""Réglages de Vigie, enregistrés dans ~/.config/vigie/reglages.json (Linux)
ou %APPDATA%\\Vigie\\reglages.json (Windows)."""

import json
import os
from dataclasses import asdict, dataclass, field, fields

if os.name == "nt":
    _ROAMING = os.environ.get("APPDATA") or os.path.expanduser(r"~\AppData\Roaming")
    _LOCAL = os.environ.get("LOCALAPPDATA") or os.path.expanduser(r"~\AppData\Local")
    CONFIG_DIR = os.path.join(_ROAMING, "Vigie")
    DATA_DIR = os.path.join(_LOCAL, "Vigie")
    CACHE_DIR = os.path.join(_LOCAL, "Vigie", "Cache")
else:
    CONFIG_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "vigie")
    DATA_DIR = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "vigie")
    CACHE_DIR = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "vigie")
# Essais : un dossier à part, pour ne pas toucher aux réglages ni aux données de l'utilisateur.
if os.environ.get("VIGIE_DOSSIER_TEST"):
    CONFIG_DIR = DATA_DIR = os.path.abspath(os.environ["VIGIE_DOSSIER_TEST"])
    CACHE_DIR = os.path.join(DATA_DIR, "Cache")
PROFILE_DIR = os.path.join(DATA_DIR, "profil")
BLOCKLIST_FILE = os.path.join(DATA_DIR, "liste-de-blocage.txt")
MODELS_DIR = os.path.join(DATA_DIR, "traduction")
SETTINGS_FILE = os.path.join(CONFIG_DIR, "reglages.json")

# Serveurs DNS chiffrés proposés (DNS-over-HTTPS).
DNS_SERVERS = {
    "adguard": ("AdGuard DNS (bloque aussi publicités et traqueurs)",
                "https://dns.adguard-dns.com/dns-query"),
    "quad9": ("Quad9 (fondation suisse à but non lucratif, bloque les sites malveillants)",
              "https://dns.quad9.net/dns-query"),
    "mullvad": ("Mullvad DNS (bloque publicités et traqueurs)",
                "https://adblock.dns.mullvad.net/dns-query"),
}

SEARCH_URL = "https://duckduckgo.com/?q="


@dataclass
class Settings:
    https_only: bool = True
    block_trackers: bool = True
    block_third_party_cookies: bool = True
    block_youtube_ads: bool = True
    send_gpc: bool = True
    secure_dns: bool = True
    dns_server: str = "adguard"
    custom_dns_url: str = ""          # ex. un AdGuard Home sur le réseau local
    offer_translation: bool = True
    clear_data_on_exit: bool = True
    search_url: str = SEARCH_URL
    startup_pages: list = field(default_factory=list)
    # Certificats non reconnus acceptés malgré tout : "hôte:port" -> empreinte SHA-256
    pinned_certificates: dict = field(default_factory=dict)
    # Mises à jour : vérification quotidienne et dernier résultat connu
    check_updates: bool = True
    last_update_check: float = 0.0
    pending_update: dict = field(default_factory=dict)
    # Import des onglets d'un autre navigateur : proposé une fois au premier lancement,
    # puis à chaque ouverture seulement si l'utilisateur le demande.
    tab_import_first_run_done: bool = False
    offer_tab_import_every_startup: bool = False
    tab_import_seen_sites: list = field(default_factory=list)   # empreintes hachées, pas d'adresses
    # Mots de passe : retenus seulement si l'utilisateur l'a demandé (question au premier lancement).
    remember_passwords: bool = False
    password_question_asked: bool = False
    password_never_sites: list = field(default_factory=list)    # « Jamais pour ce site »

    @classmethod
    def load(cls):
        try:
            with open(SETTINGS_FILE, encoding="utf-8") as fh:
                data = json.load(fh)
            known = {f.name for f in fields(cls)}
            return cls(**{k: v for k, v in data.items() if k in known})
        except (OSError, ValueError, TypeError):
            return cls()  # absent ou abîmé : valeurs par défaut

    def save(self):
        try:
            os.makedirs(CONFIG_DIR, exist_ok=True)
            tmp = SETTINGS_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(asdict(self), fh, indent=2, ensure_ascii=False)
            os.replace(tmp, SETTINGS_FILE)
        except OSError:
            pass

    def dns_url(self):
        if self.dns_server == "perso" and self.custom_dns_url.startswith("https://"):
            return self.custom_dns_url
        return DNS_SERVERS.get(self.dns_server, DNS_SERVERS["adguard"])[1]

    def dns_label(self):
        if self.dns_server == "perso" and self.custom_dns_url.startswith("https://"):
            return f"serveur personnel ({self.custom_dns_url})"
        return DNS_SERVERS.get(self.dns_server, DNS_SERVERS["adguard"])[0].split(" (")[0]
