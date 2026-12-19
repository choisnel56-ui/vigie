"""Vigie — navigateur web axé sur la vie privée : fenêtre principale."""

import concurrent.futures
import json
import os
import re
import shutil
import sys
import threading
import time
import urllib.parse

from PySide6.QtCore import (QBuffer, QByteArray, QCryptographicHash, QEvent, QLibraryInfo, QLocale,
                            QFile, QIODevice, QObject, QStandardPaths, Qt, QTimer, QTranslator, QUrl,
                            Signal, Slot)
from PySide6.QtGui import (QActionGroup, QColor, QDesktopServices, QIcon,
                           QKeySequence, QPalette, QShortcut)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import (QWebEngineCertificateError, QWebEngineContextMenuRequest,
                                     QWebEngineDownloadRequest, QWebEngineGlobalSettings,
                                     QWebEngineLoadingInfo, QWebEnginePage, QWebEnginePermission,
                                     QWebEngineProfile, QWebEngineScript, QWebEngineSettings,
                                     QWebEngineUrlRequestJob, QWebEngineUrlScheme,
                                     QWebEngineUrlSchemeHandler, qWebEngineChromiumVersion)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QMainWindow, QMenu, QMessageBox, QProgressDialog, QTabWidget,
                               QToolButton, QVBoxLayout, QWidget)

from . import blocage, compat, import_onglets, miseajour, motsdepasse, traduction
from .fenetre_import import FenetreImport
from .fenetres_mdp import BandeauMdp, ListeMotsDePasse, Question
from .reglages import CACHE_DIR, CONFIG_DIR, DATA_DIR, DNS_SERVERS, PROFILE_DIR, Settings

from . import __version__ as VERSION

APP = "Vigie"
PKG = os.path.dirname(os.path.abspath(__file__))
SCHEME = b"vigie"
ORIGIN = "vigie://interne/"
HOME = ORIGIN + "accueil.html"
HTTPS_ERR = ORIGIN + "https-erreur.html"
CERT_ERR = ORIGIN + "certificat-erreur.html"
ALLOW_HTTP = "/autoriser-http"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]"}
# Erreurs réseau où l'échec du HTTPS ne vient pas du site (pas de page d'avertissement)
NET_ERRORS_NOT_HTTPS = {-3, -105, -106, -137, -21}

# Chromium : options supplémentaires de confidentialité.
CHROMIUM_FLAGS = [
    "--no-pings",                                       # pas de « ping » de suivi sur les liens
    "--disable-domain-reliability",                     # pas de rapports de fiabilité
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",  # WebRTC ne révèle pas l'IP locale
    "--disable-background-networking",
]
# Fonctions Chromium désactivées. WebRtcHideLocalIpsWithMdns ouvre un répondeur mDNS
# (UDP 5353) sur toutes les cartes réseau, ce qui déclenche le pare-feu de Windows. Il ne
# sert qu'à remplacer l'IP locale par un nom en .local, or Vigie ne publie déjà aucune IP
# locale (disable_non_proxied_udp, WebRTCPublicInterfacesOnly).
CHROMIUM_DISABLED_FEATURES = ["WebRtcHideLocalIpsWithMdns"]


def chromium_flags(extra=()):
    """Options Chromium de Vigie, plus celles données en extra (ex. variable d'environnement).

    Chromium ne retient qu'un seul --disable-features : les listes sont donc fusionnées.
    """
    features = list(CHROMIUM_DISABLED_FEATURES)
    flags = []
    for f in [*CHROMIUM_FLAGS, *extra]:
        if f.startswith("--disable-features="):
            features += [x for x in f.split("=", 1)[1].split(",") if x and x not in features]
        else:
            flags.append(f)
    return " ".join(flags + ["--disable-features=" + ",".join(features)])

GPC_SCRIPT = ("try{Object.defineProperty(Navigator.prototype,'globalPrivacyControl',"
              "{get:()=>true,configurable:true});}catch(e){}")
# Les résultats passent en JSON : Qt ne transmet pas les tableaux JavaScript.
DETECT_SCRIPT = ("JSON.stringify([document.documentElement.lang || '', "
                 "(document.body ? document.body.innerText : '').slice(0, 3000)])")
APP_WORLD = QWebEngineScript.ScriptWorldId.ApplicationWorld  # isolé des scripts des sites


def _read(*parts):
    with open(os.path.join(PKG, *parts), encoding="utf-8") as fh:
        return fh.read()


def _qwebchannel_js():
    f = QFile(":/qtwebchannel/qwebchannel.js")
    if not f.open(QIODevice.OpenModeFlag.ReadOnly):
        return ""
    return bytes(f.readAll()).decode("utf-8")


def resource(*parts):
    return os.path.join(os.path.dirname(PKG), *parts)


def register_scheme():
    """À appeler avant la création de QApplication."""
    s = QWebEngineUrlScheme(SCHEME)
    s.setSyntax(QWebEngineUrlScheme.Syntax.Host)
    s.setFlags(QWebEngineUrlScheme.Flag.SecureScheme | QWebEngineUrlScheme.Flag.LocalScheme
               | QWebEngineUrlScheme.Flag.LocalAccessAllowed)
    QWebEngineUrlScheme.registerScheme(s)


def user_agent():
    major = qWebEngineChromiumVersion().split(".")[0]
    # Identité courante de Chrome : ne trahit ni Qt ni Vigie (moins d'empreinte numérique).
    return (f"Mozilla/5.0 ({compat.platform_token()}) AppleWebKit/537.36 (KHTML, like Gecko) "
            f"Chrome/{major}.0.0.0 Safari/537.36")


def is_web(url: QUrl):
    return url.scheme() in ("http", "https")


def short(text, n=60):
    return text if len(text) <= n else text[:n - 1] + "…"


def fmt_bytes(n):
    for unit in ("o", "Ko", "Mo", "Go"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "o" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} To"


# --------------------------------------------------------------------------
# Pages internes (vigie://interne/…)

class InternalPages(QWebEngineUrlSchemeHandler):
    MIME = {".html": b"text/html", ".css": b"text/css", ".svg": b"image/svg+xml"}

    def requestStarted(self, job):
        name = os.path.basename(job.requestUrl().path())
        path = os.path.join(PKG, "pages", name)
        ext = os.path.splitext(name)[1]
        if ext not in self.MIME or not os.path.isfile(path):
            job.fail(QWebEngineUrlRequestJob.Error.UrlNotFound)
            return
        with open(path, "rb") as fh:
            data = fh.read()
        buf = QBuffer(job)
        buf.setData(QByteArray(data))
        buf.open(QBuffer.OpenModeFlag.ReadOnly)
        job.reply(self.MIME[ext], buf)


# --------------------------------------------------------------------------
# Onglet

class Page(QWebEnginePage):
    def __init__(self, profile, tab):
        super().__init__(profile, tab)
        self.tab = tab

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):
        return self.tab.win.on_navigation(self.tab, url, nav_type, is_main_frame)

    def createWindow(self, wtype):
        # Ouverture demandée par un clic : nouvel onglet (les fenêtres surgissantes
        # sans clic sont refusées par le moteur, JavascriptCanOpenWindows = faux).
        background = wtype == QWebEnginePage.WebWindowType.WebBrowserBackgroundTab
        new = self.tab.win.new_tab(None, private=self.tab.private, background=background)
        return new.page()

    def javaScriptConsoleMessage(self, *args):
        pass


class PontMdp(QObject):
    """Pont entre le script des mots de passe (monde JavaScript isolé) et Vigie.
    Le site concerné est toujours déduit de l'adresse de l'onglet, jamais de ce que dit la page."""

    def __init__(self, tab):
        super().__init__(tab)
        self.tab = tab
        self.identifiant_attente = None    # (origine, identifiant) d'une connexion en deux étapes

    @Slot(str, str)
    def soumis(self, utilisateur, mot_de_passe):
        self.tab.win.on_password_submitted(self.tab, utilisateur, mot_de_passe)

    @Slot(str)
    def identifiant(self, valeur):
        o = motsdepasse.origine(self.tab.url().toString())
        if o and valeur:
            self.identifiant_attente = (o, valeur[:200])

    @Slot(result="QVariantMap")
    def demander(self):
        return self.tab.win.password_for(self.tab)


class Tab(QWebEngineView):
    def __init__(self, win, private):
        super().__init__()
        self.win = win
        self.private = private
        profile = win.private_profile if private else win.profile
        self.setPage(Page(profile, self))
        self.interceptor = blocage.Interceptor(win.settings, self)
        self.page().setUrlRequestInterceptor(self.interceptor)
        self.pending_upgrade = None       # (url https tentée, url http d'origine)
        self.is_english = False
        self.translated = False
        self.auto_translate_host = None
        self.tr_gen = 0
        self.closed = False
        self.pont_mdp = None
        if not private:   # jamais de mot de passe dans un onglet privé
            self.pont_mdp = PontMdp(self)
            self.canal = QWebChannel(self.page())
            self.canal.registerObject("vigieMdp", self.pont_mdp)
            self.page().setWebChannel(self.canal, int(APP_WORLD.value))

    def contextMenuEvent(self, event):
        self.win.context_menu(self, event)


class _Signals(QObject):
    translated = Signal(object, int, object)   # onglet, génération, paires (id, texte)
    model_progress = Signal(int, int)
    model_done = Signal(object)                 # None ou message d'erreur
    blocklist_done = Signal(object)             # nombre ou message d'erreur
    update_checked = Signal(object, bool)       # résultat (ou message d'erreur), demandé par l'utilisateur
    update_done = Signal(object)                # compte rendu ou exception


# --------------------------------------------------------------------------
# Fenêtre principale

class MainWindow(QMainWindow):
    def __init__(self, urls=(), private=False):
        super().__init__()
        self.settings = Settings.load()
        self.http_allowed = set()
        self.permission_decisions = {}
        self.closed_tabs = []
        self.devtools = []
        self.sig = _Signals()
        self.sig.translated.connect(self._on_translated)
        self.sig.blocklist_done.connect(self._on_blocklist_done)
        self.sig.update_checked.connect(self._on_update_checked)
        self.sig.update_done.connect(self._on_update_done)
        self.updating = False
        self.restart_urls = None
        self.translator = traduction.Translator()
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        self._exit_cleanup_done = False
        self._import_open = False
        self.coffre = motsdepasse.Coffre()
        self.mdp_attente = None    # (onglet, origine, identifiant, mot de passe) en attente de réponse

        blocage.load()
        self.scheme_handler = InternalPages(self)
        self.profile = self._make_profile(private=False)
        self.private_profile = self._make_profile(private=True)
        self._build_ui()

        start = [u for u in urls if u] or [u for u in self.settings.startup_pages if u.startswith("http")]
        for u in start or [HOME]:
            self.new_tab(self._url_from_input(u) if u != HOME else QUrl(HOME))
        self.tabs.setCurrentIndex(0)
        if private:
            self.new_tab(QUrl(HOME), private=True)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._update_shield)
        self.timer.start(500)

        self._show_update_state()
        if self.settings.check_updates and \
                time.time() - self.settings.last_update_check > miseajour.CHECK_INTERVAL:
            QTimer.singleShot(15000, lambda: self.check_updates(manual=False))
        self.ask_startup_questions = True      # désactivé par l'autotest
        QTimer.singleShot(700, lambda: self.ask_startup_questions and self._startup_questions())

    # ---- profils ----------------------------------------------------------
    def _make_profile(self, private):
        if private:
            p = QWebEngineProfile(self)                    # hors ligne : rien n'est écrit sur le disque
        else:
            p = QWebEngineProfile("vigie", self)
            p.setPersistentStoragePath(PROFILE_DIR)
            p.setCachePath(os.path.join(CACHE_DIR, "cache"))
            p.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.AllowPersistentCookies)
        p.setHttpUserAgent(user_agent())
        p.setHttpAcceptLanguage("fr-FR,fr;q=0.9,en;q=0.6")
        p.setSpellCheckEnabled(False)
        p.setPersistentPermissionsPolicy(QWebEngineProfile.PersistentPermissionsPolicy.AskEveryTime)
        s = p.settings()
        A = QWebEngineSettings.WebAttribute
        s.setAttribute(A.HyperlinkAuditingEnabled, False)     # pas de « ping » de suivi
        s.setAttribute(A.DnsPrefetchEnabled, False)
        s.setAttribute(A.WebRTCPublicInterfacesOnly, True)
        s.setAttribute(A.JavascriptCanOpenWindows, False)     # fenêtres surgissantes bloquées
        s.setAttribute(A.LocalContentCanAccessRemoteUrls, False)
        s.setAttribute(A.PluginsEnabled, False)
        s.setAttribute(A.FullScreenSupportEnabled, True)
        s.setAttribute(A.PdfViewerEnabled, True)
        s.setAttribute(A.ScrollAnimatorEnabled, True)
        p.installUrlSchemeHandler(SCHEME, self.scheme_handler)
        p.downloadRequested.connect(self.on_download)
        p.cookieStore().setCookieFilter(self._cookie_filter)
        self._install_scripts(p)
        return p

    def _cookie_filter(self, request):
        return not (self.settings.block_third_party_cookies and request.thirdParty)

    def _install_scripts(self, profile):
        scripts = profile.scripts()
        for old in (scripts.find("vigie-gpc") + scripts.find("vigie-youtube") + scripts.find("vigie-google")
                    + scripts.find("vigie-mdp")):
            scripts.remove(old)
        if self.settings.remember_passwords and not profile.isOffTheRecord():
            sc = QWebEngineScript()
            sc.setName("vigie-mdp")
            sc.setSourceCode(_qwebchannel_js() + "\n" + _read("scripts", "motsdepasse.js"))
            sc.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentReady)
            sc.setWorldId(APP_WORLD)          # isolé des scripts du site
            sc.setRunsOnSubFrames(False)      # page principale seulement
            scripts.insert(sc)
        defs = [("vigie-google", compat.firefox_script())]   # connexion Google (voir compat.py)
        if self.settings.send_gpc:
            defs.append(("vigie-gpc", GPC_SCRIPT))
        if self.settings.block_youtube_ads:
            defs.append(("vigie-youtube", _read("scripts", "youtube-adblock.js")))
        for name, src in defs:
            sc = QWebEngineScript()
            sc.setName(name)
            sc.setSourceCode(src)
            sc.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
            sc.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
            sc.setRunsOnSubFrames(True)
            scripts.insert(sc)

    # ---- interface --------------------------------------------------------
    def _build_ui(self):
        self.setWindowTitle(APP)
        self.resize(1280, 860)
        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        bar = QWidget(objectName="barre")
        row = QHBoxLayout(bar)
        row.setContentsMargins(6, 5, 6, 5)
        row.setSpacing(4)

        def btn(text, tip, slot):
            b = QToolButton(text=text, toolTip=tip, autoRaise=True)
            b.setObjectName("bouton")
            b.clicked.connect(slot)
            row.addWidget(b)
            return b

        self.b_back = btn("←", "Page précédente (Alt+←)", lambda: self._cur() and self._cur().back())
        self.b_fwd = btn("→", "Page suivante (Alt+→)", lambda: self._cur() and self._cur().forward())
        self.b_reload = btn("⟳", "Actualiser (F5)", self._reload_or_stop)
        btn("⌂", "Accueil", lambda: self._cur() and self._cur().setUrl(QUrl(HOME)))

        self.lock = QLabel(objectName="cadenas")
        self.lock.setFixedWidth(22)
        self.lock.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.address = QLineEdit(objectName="adresse")
        self.address.setPlaceholderText("Rechercher avec DuckDuckGo ou saisir une adresse")
        self.address.returnPressed.connect(lambda: self.navigate_from_input(self.address.text()))
        addr = QWidget(objectName="cadreAdresse")
        al = QHBoxLayout(addr)
        al.setContentsMargins(8, 0, 4, 0)
        al.setSpacing(2)
        al.addWidget(self.lock)
        al.addWidget(self.address, 1)
        row.addWidget(addr, 1)

        self.b_translate = btn("Traduire", "Traduire la page en français, sur votre ordinateur",
                               self.toggle_translation)
        self.b_translate.setObjectName("traduire")
        self.b_translate.hide()
        self.b_update = btn("⬆", "Mises à jour", self.on_update_button)
        self.b_update.setObjectName("maj")
        self.b_shield = btn("🛡 0", "Protection", self.show_protection)
        self.b_shield.setObjectName("bouclier")
        self.b_menu = QToolButton(text="☰", toolTip="Menu", autoRaise=True)
        self.b_menu.setObjectName("bouton")
        self.b_menu.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.b_menu.setMenu(self._build_menu())
        row.addWidget(self.b_menu)
        lay.addWidget(bar)
        self.bandeau_mdp = BandeauMdp()
        self.bandeau_mdp.reponse.connect(self._on_password_answer)
        lay.addWidget(self.bandeau_mdp)

        self.tabs = QTabWidget(documentMode=True, tabsClosable=True, movable=True)
        self.tabs.tabBar().setElideMode(Qt.TextElideMode.ElideRight)
        self.tabs.tabBar().setExpanding(False)
        self.tabs.tabCloseRequested.connect(lambda i: self.close_tab(self.tabs.widget(i)))
        self.tabs.currentChanged.connect(self._on_current_changed)
        plus = QToolButton(text="+", toolTip="Nouvel onglet (Ctrl+T)", autoRaise=True)
        plus.setObjectName("plus")
        plus.clicked.connect(lambda: self.new_tab(QUrl(HOME)))
        self.tabs.setCornerWidget(plus, Qt.Corner.TopRightCorner)
        self.tabs.tabBar().tabBarClicked.connect(lambda i: None)
        self.tabs.tabBar().installEventFilter(self)
        lay.addWidget(self.tabs, 1)

        # Barre de recherche dans la page
        self.findbar = QWidget(objectName="recherche")
        fl = QHBoxLayout(self.findbar)
        fl.setContentsMargins(8, 4, 8, 4)
        fl.addWidget(QLabel("Rechercher dans la page :"))
        self.find_edit = QLineEdit()
        self.find_edit.textChanged.connect(lambda t: self._find(t))
        self.find_edit.returnPressed.connect(lambda: self._find(self.find_edit.text()))
        fl.addWidget(self.find_edit, 1)
        self.find_info = QLabel()
        fl.addWidget(self.find_info)
        for text, tip, back in (("▲", "Précédent (Maj+Entrée)", True), ("▼", "Suivant (Entrée)", False)):
            b = QToolButton(text=text, toolTip=tip, autoRaise=True)
            b.clicked.connect(lambda _=False, bk=back: self._find(self.find_edit.text(), bk))
            fl.addWidget(b)
        close = QToolButton(text="✕", toolTip="Fermer (Échap)", autoRaise=True)
        close.clicked.connect(self._close_find)
        fl.addWidget(close)
        self.findbar.hide()
        lay.addWidget(self.findbar)
        self.setCentralWidget(central)

        self.status = self.statusBar()
        self.status.setSizeGripEnabled(False)

        self._shortcuts()

    def _shortcuts(self):
        def sc(keys, slot):
            for k in ([keys] if isinstance(keys, (str, QKeySequence.StandardKey)) else keys):
                QShortcut(QKeySequence(k), self, activated=slot,
                          context=Qt.ShortcutContext.ApplicationShortcut)
        sc("Ctrl+T", lambda: self.new_tab(QUrl(HOME)))
        sc("Ctrl+Shift+N", lambda: self.new_tab(QUrl(HOME), private=True))
        sc("Ctrl+W", lambda: self.close_tab(self._cur()))
        sc("Ctrl+Shift+T", self.reopen_closed_tab)
        sc(["Ctrl+L", "F6", "Alt+D"], self._focus_address)
        sc(["F5", "Ctrl+R"], lambda: self._cur() and self._cur().reload())
        sc(["Ctrl+Tab", "Ctrl+PgDown"], lambda: self._cycle(1))
        sc(["Ctrl+Shift+Tab", "Ctrl+PgUp"], lambda: self._cycle(-1))
        sc("Alt+Left", lambda: self._cur() and self._cur().back())
        sc("Alt+Right", lambda: self._cur() and self._cur().forward())
        sc("Ctrl+S", lambda: self.save_page("mhtml"))
        sc("Ctrl+P", lambda: self.save_page("pdf"))
        sc("F12", self.open_devtools)
        sc("F11", lambda: self.set_fullscreen(not self.isFullScreen()))
        sc("Ctrl+F", self._open_find)
        sc("Escape", self._escape)
        sc(["Ctrl++", "Ctrl+="], lambda: self._zoom(1.1))
        sc("Ctrl+-", lambda: self._zoom(1 / 1.1))
        sc("Ctrl+0", lambda: self._zoom(0))
        for i in range(1, 9):
            sc(f"Alt+{i}", lambda i=i: self.tabs.setCurrentIndex(min(i, self.tabs.count()) - 1))

    def _build_menu(self):
        m = QMenu(self)
        self.menu = m

        def act(menu, text, slot, shortcut=None):
            a = menu.addAction(text)
            a.triggered.connect(slot)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
                a.setShortcutVisibleInContextMenu(True)
            return a

        act(m, "Nouvel onglet", lambda: self.new_tab(QUrl(HOME)), "Ctrl+T")
        act(m, "Nouvel onglet privé", lambda: self.new_tab(QUrl(HOME), private=True), "Ctrl+Shift+N")
        act(m, "Rouvrir l'onglet fermé", self.reopen_closed_tab, "Ctrl+Shift+T")
        act(m, "Importer les onglets d'un autre navigateur…", lambda: self.import_tabs())
        self.startup_menu = m.addMenu("Pages de démarrage")
        self.startup_menu.aboutToShow.connect(self._fill_startup_menu)
        m.addSeparator()

        save = m.addMenu("Enregistrer la page")
        act(save, "Page complète (.mhtml)", lambda: self.save_page("mhtml"), "Ctrl+S")
        act(save, "PDF", lambda: self.save_page("pdf"), "Ctrl+P")
        act(save, "Texte (.txt)", lambda: self.save_page("txt"))
        save.addSeparator()
        act(save, "Ouvrir le dossier des pages enregistrées",
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self._save_dir())))
        act(m, "Copier le lien de la page", self.copy_link)
        act(m, "Copier le texte de la page (ou la sélection)", self.copy_text)
        act(m, "Rechercher dans la page", self._open_find, "Ctrl+F")
        m.addSeparator()

        S = self.settings
        self.toggles = {}

        def toggle(text, key, after=None):
            a = m.addAction(text)
            a.setCheckable(True)
            a.setChecked(getattr(S, key))
            a.toggled.connect(lambda on, k=key, f=after: self._set_option(k, on, f))
            self.toggles[key] = a
            return a

        toggle("Mode HTTPS uniquement", "https_only")
        toggle("Bloquer traqueurs et publicités", "block_trackers")
        toggle("Bloquer les cookies tiers", "block_third_party_cookies")
        toggle("Bloquer les publicités YouTube", "block_youtube_ads", self._reinstall_scripts)
        toggle("Envoyer le signal « Ne pas vendre » (GPC)", "send_gpc", self._reinstall_scripts)

        dns = m.addMenu("DNS chiffré")
        a = dns.addAction("Activé (sans repli sur le DNS de la box)")
        a.setCheckable(True)
        a.setChecked(S.secure_dns)
        a.toggled.connect(lambda on: self._set_option("secure_dns", on, self._restart_needed))
        self.toggles["secure_dns"] = a
        dns.addSeparator()
        group = QActionGroup(self)
        for key, (label, _url) in DNS_SERVERS.items():
            r = dns.addAction(label)
            r.setCheckable(True)
            r.setChecked(S.dns_server == key)
            r.triggered.connect(lambda _=False, k=key: self._set_dns(k))
            group.addAction(r)
        r = dns.addAction("Serveur personnel (ex. AdGuard Home sur votre réseau)…")
        r.setCheckable(True)
        r.setChecked(S.dns_server == "perso")
        r.triggered.connect(lambda: self._set_dns("perso"))
        group.addAction(r)

        toggle("Proposer la traduction en français", "offer_translation", self._refresh_translate_button)
        toggle("Effacer les données à la fermeture", "clear_data_on_exit")
        toggle("Retenir les mots de passe", "remember_passwords", self._on_remember_passwords_changed)
        act(m, "Mots de passe enregistrés…", self.show_passwords)
        toggle("Proposer d'importer les onglets d'un autre navigateur à chaque ouverture",
               "offer_tab_import_every_startup")
        m.addSeparator()
        act(m, "Mettre à jour Vigie…", self.on_update_button)
        toggle("Vérifier les mises à jour chaque jour", "check_updates")
        act(m, "Mettre à jour la liste de blocage", self.update_blocklist)
        act(m, "Effacer les données de navigation maintenant", self.clear_data_now)
        act(m, "Protection : résumé", self.show_protection)
        m.addSeparator()
        act(m, "Outils de développement", self.open_devtools, "F12")
        act(m, "À propos de Vigie", self.show_about)
        return m

    # ---- options ----------------------------------------------------------
    def _set_option(self, key, on, after=None):
        setattr(self.settings, key, on)
        self.settings.save()
        if after:
            after()

    def _reinstall_scripts(self):
        self._install_scripts(self.profile)
        self._install_scripts(self.private_profile)
        self.status.showMessage("Réglage appliqué aux pages ouvertes après actualisation.", 5000)

    def _restart_needed(self):
        QMessageBox.information(self, APP, "Ce réglage prendra effet au prochain démarrage de Vigie.")

    def _set_dns(self, key):
        if key == "perso":
            url, ok = QInputDialog.getText(
                self, "DNS chiffré personnel",
                "Adresse DNS-over-HTTPS de votre serveur (doit commencer par https://)\n"
                "Exemple pour un AdGuard Home : https://adguard.maison.lan/dns-query",
                text=self.settings.custom_dns_url)
            if not ok or not url.strip().startswith("https://"):
                if ok:
                    QMessageBox.warning(self, APP, "L'adresse doit commencer par https://")
                self._sync_dns_menu()
                return
            self.settings.custom_dns_url = url.strip()
        self.settings.dns_server = key
        self.settings.save()
        self._restart_needed()

    def _sync_dns_menu(self):
        pass  # le groupe d'options reste cohérent avec le réglage enregistré au prochain démarrage

    # ---- onglets ----------------------------------------------------------
    def _cur(self):
        w = self.tabs.currentWidget()
        return w if isinstance(w, Tab) else None

    def new_tab(self, url=None, private=False, background=False):
        tab = Tab(self, private)
        page = tab.page()
        tab.titleChanged.connect(lambda t, tb=tab: self._on_title(tb, t))
        tab.iconChanged.connect(lambda ic, tb=tab: self._set_tab_icon(tb, ic))
        tab.urlChanged.connect(lambda u, tb=tab: tb is self._cur() and self._update_chrome())
        tab.loadStarted.connect(lambda tb=tab: tb is self._cur() and self._update_chrome())
        tab.loadFinished.connect(lambda ok, tb=tab: self._on_load_finished(tb, ok))
        page.loadingChanged.connect(lambda info, tb=tab: self._on_loading_changed(tb, info))
        page.linkHovered.connect(lambda link: self.status.showMessage(link, 4000) if link else self.status.clearMessage())
        page.certificateError.connect(lambda err, tb=tab: self._on_cert_error(tb, err))
        page.permissionRequested.connect(self._on_permission)
        page.fullScreenRequested.connect(self._on_fullscreen)
        page.findTextFinished.connect(self._on_find_result)
        page.renderProcessTerminated.connect(
            lambda status, code, tb=tab: self.status.showMessage(
                "La page a cessé de fonctionner : actualisez-la (F5).", 8000))
        idx = self.tabs.insertTab(self.tabs.currentIndex() + 1 if self.tabs.count() else 0,
                                  tab, "Nouvel onglet")
        if private:
            self.tabs.setTabToolTip(idx, "Onglet privé : rien n'est conservé")
        self._style_tab(tab)
        if url is not None:
            tab.setUrl(url)
        if not background:
            self.tabs.setCurrentWidget(tab)
            if url is not None and url.toString() == HOME:
                QTimer.singleShot(0, self._focus_address)
        return tab

    def _style_tab(self, tab):
        idx = self.tabs.indexOf(tab)
        if idx >= 0 and tab.private:
            self.tabs.tabBar().setTabTextColor(idx, QColor("#C9A7FF"))

    def close_tab(self, tab):
        if tab is None:
            return
        idx = self.tabs.indexOf(tab)
        if idx < 0:
            return
        if not tab.private and is_web(tab.url()):
            self.closed_tabs.append(tab.url())
            self.closed_tabs = self.closed_tabs[-20:]
        tab.closed = True
        if self.mdp_attente and self.mdp_attente[0] is tab:
            self.mdp_attente = None
            self.bandeau_mdp.hide()
        self.tabs.removeTab(idx)
        tab.page().setUrlRequestInterceptor(None)
        tab.deleteLater()
        if self.tabs.count() == 0:
            self.close()

    def reopen_closed_tab(self):
        if self.closed_tabs:
            self.new_tab(self.closed_tabs.pop())

    def _cycle(self, step):
        n = self.tabs.count()
        if n:
            self.tabs.setCurrentIndex((self.tabs.currentIndex() + step) % n)

    def _on_title(self, tab, title):
        idx = self.tabs.indexOf(tab)
        if idx < 0:
            return
        text = title or tab.url().toString() or "Nouvel onglet"
        if tab.url().toString() == HOME:
            text = "Nouvel onglet"
        label = ("🕶 " if tab.private else "") + short(text, 28)
        self.tabs.setTabText(idx, label)
        self.tabs.setTabToolTip(idx, text + ("\n(onglet privé)" if tab.private else ""))
        if tab is self._cur():
            self.setWindowTitle(f"{text} — {APP}" if text != "Nouvel onglet" else APP)

    def _set_tab_icon(self, tab, icon):
        idx = self.tabs.indexOf(tab)
        if idx >= 0:
            self.tabs.setTabIcon(idx, icon)

    def _on_current_changed(self, _idx):
        tab = self._cur()
        if tab:
            self._on_title(tab, tab.title())
        self._update_chrome()
        self._close_find()
        self._sync_password_bar()

    def eventFilter(self, obj, event):
        # Clic du milieu sur un onglet : fermeture
        if obj is self.tabs.tabBar() and event.type() == event.Type.MouseButtonRelease \
                and event.button() == Qt.MouseButton.MiddleButton:
            idx = obj.tabAt(event.position().toPoint())
            if idx >= 0:
                self.close_tab(self.tabs.widget(idx))
                return True
        return super().eventFilter(obj, event)

    # ---- barre d'adresse --------------------------------------------------
    def _update_chrome(self):
        tab = self._cur()
        if not tab:
            return
        url = tab.url()
        text = url.toString()
        internal = url.scheme() == "vigie"
        if not self.address.hasFocus() or not self.address.isModified():
            self.address.setText("" if internal else text)
            self.address.setCursorPosition(0)
            self.address.setModified(False)
        if url.scheme() == "https":
            self.lock.setText("🔒")
            self.lock.setToolTip("Connexion chiffrée (HTTPS)")
        elif url.scheme() == "http":
            self.lock.setText("⚠")
            self.lock.setToolTip("Connexion NON chiffrée : évitez d'y saisir des informations")
        else:
            self.lock.setText("")
            self.lock.setToolTip("")
        self.address.setProperty("prive", tab.private)
        self.address.parentWidget().setProperty("prive", tab.private)
        self.address.parentWidget().style().polish(self.address.parentWidget())
        self.b_back.setEnabled(tab.history().canGoBack())
        self.b_fwd.setEnabled(tab.history().canGoForward())
        loading = tab.page().isLoading() if hasattr(tab.page(), "isLoading") else False
        self.b_reload.setText("✕" if loading else "⟳")
        self.b_reload.setToolTip("Arrêter le chargement" if loading else "Actualiser (F5)")
        self._refresh_translate_button()
        self._update_shield()

    def _reload_or_stop(self):
        tab = self._cur()
        if tab:
            if self.b_reload.text() == "✕":
                tab.stop()
            else:
                tab.reload()

    def _focus_address(self):
        self.address.setFocus()
        self.address.selectAll()

    def _url_from_input(self, text):
        text = text.strip()
        if re.match(r"^(https?|vigie|view-source|about|file):", text, re.I):
            return QUrl(text)
        host = text.split("/")[0]
        if " " not in text and ("." in host or host.startswith("localhost") or
                                re.match(r"^\[?[0-9a-f:.]+\]?(:\d+)?$", host, re.I)):
            return QUrl("https://" + text)
        return QUrl(self.settings.search_url + urllib.parse.quote_plus(text))

    def navigate_from_input(self, text):
        if not text.strip():
            return
        tab = self._cur() or self.new_tab()
        tab.setUrl(self._url_from_input(text))
        self.address.setModified(False)
        tab.setFocus()

    # ---- navigation et sécurité ------------------------------------------
    def on_navigation(self, tab, url, nav_type, is_main):
        if url.scheme() == "vigie":
            if url.path() == ALLOW_HTTP:
                # Bouton « Continuer en HTTP » : accepté seulement depuis la page d'avertissement.
                target = urllib.parse.parse_qs(url.query(QUrl.ComponentFormattingOption.FullyEncoded)).get("url", [""])[0]
                shown = tab.history().currentItem().url().toString()
                if (nav_type == QWebEnginePage.NavigationType.NavigationTypeLinkClicked
                        and shown.startswith(HTTPS_ERR) and target.startswith("http://")):
                    self.http_allowed.add(QUrl(target).host().lower())
                    QTimer.singleShot(0, lambda: tab.setUrl(QUrl(target)))
                return False
            return True
        NT = QWebEnginePage.NavigationType
        if (is_main and is_web(url) and nav_type in (NT.NavigationTypeLinkClicked, NT.NavigationTypeFormSubmitted)
                and tab.history().currentItem().url().scheme() == "vigie"):
            # Recherche ou lien depuis une page interne : les pages internes n'ont pas accès au
            # réseau (sécurité), c'est donc Vigie qui ouvre le site, comme depuis la barre d'adresse.
            QTimer.singleShot(0, lambda: tab.setUrl(url))
            return False
        if url.scheme() in ("file", "view-source") and \
                nav_type != QWebEnginePage.NavigationType.NavigationTypeTyped:
            return False   # un site ne peut pas ouvrir les fichiers de l'ordinateur
        if (url.scheme() == "http" and self.settings.https_only
                and url.host().lower() not in LOCAL_HOSTS
                and url.host().lower() not in self.http_allowed):
            if is_main:
                if tab.pending_upgrade and tab.pending_upgrade[0].host() == url.host():
                    # Le site renvoie lui-même du HTTPS vers le HTTP : il n'a pas de vraie
                    # version sécurisée. On prévient au lieu de boucler ou de basculer en clair.
                    original = tab.pending_upgrade[1]
                    tab.pending_upgrade = None
                    q = urllib.parse.quote(original, safe="")
                    QTimer.singleShot(0, lambda: tab.setUrl(QUrl(f"{HTTPS_ERR}?url={q}")))
                    return False
                https = QUrl(url)
                https.setScheme("https")
                if https.port() == 80:
                    https.setPort(-1)
                tab.pending_upgrade = (https, url.toString())
                QTimer.singleShot(0, lambda: tab.setUrl(https))
            return False  # cadres HTTP dans une page : refusés
        if is_main and nav_type != QWebEnginePage.NavigationType.NavigationTypeRedirect:
            tab.interceptor.blocked = 0
            if tab is self._cur():
                self._update_shield()
        return True

    def _on_loading_changed(self, tab, info):
        st = info.status()
        if tab.pending_upgrade and st in (QWebEngineLoadingInfo.LoadStatus.LoadFailedStatus,
                                          QWebEngineLoadingInfo.LoadStatus.LoadSucceededStatus):
            https, original = tab.pending_upgrade
            same = info.url().scheme() == "https" and info.url().host() == https.host()
            if same:
                tab.pending_upgrade = None
                if st == QWebEngineLoadingInfo.LoadStatus.LoadFailedStatus \
                        and info.errorCode() not in NET_ERRORS_NOT_HTTPS:
                    # Le site ne répond pas en HTTPS : on prévient au lieu de basculer en clair.
                    q = urllib.parse.quote(original, safe="")
                    QTimer.singleShot(0, lambda: tab.setUrl(QUrl(f"{HTTPS_ERR}?url={q}")))
        if tab is self._cur():
            self._update_chrome()

    def _on_cert_error(self, tab, err):
        url = err.url()
        chain = err.certificateChain()
        if chain:
            digest = chain[0].digest(QCryptographicHash.Algorithm.Sha256).toHex().data().decode()
            port = url.port(443)
            pinned = self.settings.pinned_certificates.get(f"{url.host()}:{port}", "")
            if pinned and pinned.replace(":", "").replace(" ", "").lower() == digest.lower():
                err.acceptCertificate()
                return
        err.rejectCertificate()
        if err.isMainFrame():
            T = QWebEngineCertificateError.Type
            why = {T.CertificateDateInvalid: "expired", T.CertificateCommonNameInvalid: "name",
                   T.CertificateRevoked: "revoked",
                   T.CertificateAuthorityInvalid: "untrusted"}.get(err.type(), "")
            tab.pending_upgrade = None
            q = urllib.parse.quote(url.toString(), safe="")
            QTimer.singleShot(0, lambda: tab.setUrl(QUrl(f"{CERT_ERR}?url={q}&why={why}")))

    def _on_permission(self, perm):
        T = QWebEnginePermission.PermissionType
        ptype = perm.permissionType()
        if ptype in (T.LocalFontsAccess, T.Unsupported, T.Notifications):
            # Polices : servent surtout à établir une « empreinte » de l'ordinateur.
            # Notifications : Vigie ne les affiche pas ; les sites s'en servent pour relancer.
            perm.deny()
            return
        origin = perm.origin().toString()
        key = (origin, ptype)
        if key in self.permission_decisions:
            perm.grant() if self.permission_decisions[key] else perm.deny()
            return
        names = {T.MediaAudioCapture: "votre micro", T.MediaVideoCapture: "votre caméra",
                 T.MediaAudioVideoCapture: "votre caméra et votre micro",
                 T.DesktopVideoCapture: "votre écran", T.DesktopAudioVideoCapture: "votre écran et le son",
                 T.MouseLock: "la capture de la souris", T.Notifications: "l'envoi de notifications",
                 T.Geolocation: "votre position", T.ClipboardReadWrite: "le presse-papiers"}
        r = QMessageBox.question(
            self, f"{APP} — Autorisation",
            f"Le site {origin} demande l'accès à : {names.get(ptype, 'une fonction de l’ordinateur')}.\n\n"
            "Autoriser jusqu'à la fermeture de Vigie ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        ok = r == QMessageBox.StandardButton.Yes
        self.permission_decisions[key] = ok
        perm.grant() if ok else perm.deny()

    def _on_fullscreen(self, req):
        req.accept()
        self.set_fullscreen(req.toggleOn(), from_page=True)

    def set_fullscreen(self, on, from_page=False):
        bars = [self.centralWidget().layout().itemAt(0).widget(), self.tabs.tabBar(), self.statusBar()]
        if on:
            self._was_maximized = self.isMaximized()
            for w in bars:
                w.hide()
            self.showFullScreen()
        else:
            for w in bars:
                w.show()
            self.showMaximized() if getattr(self, "_was_maximized", False) else self.showNormal()
            tab = self._cur()
            if tab and not from_page:
                tab.triggerPageAction(QWebEnginePage.WebAction.ExitFullScreen)

    def _escape(self):
        if self.isFullScreen():
            self.set_fullscreen(False)
        elif self.findbar.isVisible():
            self._close_find()
        elif self._cur():
            self._cur().stop()

    def _update_shield(self):
        tab = self._cur()
        n = tab.interceptor.blocked if tab else 0
        self.b_shield.setText(f"🛡 {n}")
        self.b_shield.setToolTip(f"{n} élément(s) bloqué(s) sur cette page — cliquez pour le détail")

    # ---- téléchargements --------------------------------------------------
    def on_download(self, req):
        if req.isSavePageDownload():
            req.accept()
            req.isFinishedChanged.connect(lambda r=req: r.isFinished() and self._saved(r))
            return
        name = req.downloadFileName()
        size = req.totalBytes()
        msg = (f"Télécharger ce fichier ?\n\nNom : {name}\nSource : {short(req.url().toString(), 100)}"
               + (f"\nTaille : {fmt_bytes(size)}" if size > 0 else "")
               + "\n\nN'ouvrez que les fichiers provenant de sites de confiance.")
        r = QMessageBox.question(self, f"{APP} — Téléchargement", msg,
                                 QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                 QMessageBox.StandardButton.No)
        if r != QMessageBox.StandardButton.Yes:
            req.cancel()
            return
        folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        os.makedirs(folder, exist_ok=True)
        req.setDownloadDirectory(folder)
        req.accept()
        req.receivedBytesChanged.connect(lambda r=req: self._download_progress(r))
        req.isFinishedChanged.connect(lambda r=req: r.isFinished() and self._download_done(r))

    def _download_progress(self, r):
        total = r.totalBytes()
        part = f" sur {fmt_bytes(total)}" if total > 0 else ""
        self.status.showMessage(f"Téléchargement de {r.downloadFileName()} : "
                                f"{fmt_bytes(r.receivedBytes())}{part}", 3000)

    def _download_done(self, r):
        path = os.path.join(r.downloadDirectory(), r.downloadFileName())
        if r.state() == QWebEngineDownloadRequest.DownloadState.DownloadCompleted:
            box = QMessageBox(QMessageBox.Icon.Information, APP, f"Téléchargement terminé :\n{path}",
                              parent=self)
            open_btn = box.addButton("Ouvrir le dossier", QMessageBox.ButtonRole.ActionRole)
            box.addButton(QMessageBox.StandardButton.Close)
            box.exec()
            if box.clickedButton() is open_btn:
                QDesktopServices.openUrl(QUrl.fromLocalFile(r.downloadDirectory()))
        elif r.state() == QWebEngineDownloadRequest.DownloadState.DownloadInterrupted:
            QMessageBox.warning(self, APP, f"Le téléchargement de {r.downloadFileName()} a échoué :\n"
                                f"{r.interruptReasonString()}")

    # ---- enregistrement, copie, recherche ---------------------------------
    def _save_dir(self):
        docs = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        path = os.path.join(docs, "Pages enregistrées (Vigie)")
        os.makedirs(path, exist_ok=True)
        return path

    def _save_path(self, tab, ext):
        title = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", tab.title() or tab.url().host() or "page").strip()
        base = os.path.join(self._save_dir(), short(title, 80).rstrip("…") or "page")
        path, n = f"{base}.{ext}", 2
        while os.path.exists(path):
            path, n = f"{base} ({n}).{ext}", n + 1
        return path

    def save_page(self, kind):
        tab = self._cur()
        if not tab or not is_web(tab.url()):
            self.status.showMessage("Rien à enregistrer sur cette page.", 4000)
            return
        path = self._save_path(tab, {"mhtml": "mhtml", "pdf": "pdf", "txt": "txt"}[kind])
        if kind == "mhtml":
            tab.page().save(path, QWebEngineDownloadRequest.SavePageFormat.MimeHtmlSaveFormat)
        elif kind == "pdf":
            def done(p, ok, tb=tab):
                tb.page().pdfPrintingFinished.disconnect(done)
                self._saved_path(p, ok)
            tab.page().pdfPrintingFinished.connect(done)
            tab.page().printToPdf(path)
        else:
            def write(text):
                try:
                    with open(path, "w", encoding="utf-8") as fh:
                        fh.write(text)
                    self._saved_path(path, True)
                except OSError:
                    self._saved_path(path, False)
            tab.page().toPlainText(write)

    def _saved(self, r):
        ok = r.state() == QWebEngineDownloadRequest.DownloadState.DownloadCompleted
        self._saved_path(os.path.join(r.downloadDirectory(), r.downloadFileName()), ok)

    def _saved_path(self, path, ok):
        self.status.showMessage(f"Page enregistrée : {path}" if ok else
                                f"Échec de l'enregistrement de {path}", 8000)

    def copy_link(self):
        tab = self._cur()
        if tab and is_web(tab.url()):
            QApplication.clipboard().setText(tab.url().toString())
            self.status.showMessage("Lien copié.", 3000)

    def copy_text(self):
        tab = self._cur()
        if not tab:
            return
        if tab.page().hasSelection():
            QApplication.clipboard().setText(tab.page().selectedText())
            self.status.showMessage("Sélection copiée.", 3000)
        else:
            tab.page().toPlainText(lambda t: (QApplication.clipboard().setText(t),
                                              self.status.showMessage("Texte de la page copié.", 3000)))

    def _open_find(self):
        self.findbar.show()
        self.find_edit.setFocus()
        self.find_edit.selectAll()

    def _close_find(self):
        if self.findbar.isVisible():
            self.findbar.hide()
            if self._cur():
                self._cur().findText("")

    def _find(self, text, backward=False):
        tab = self._cur()
        if not tab:
            return
        flags = QWebEnginePage.FindFlag.FindBackward if backward or \
            QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier else QWebEnginePage.FindFlag(0)
        tab.findText(text, flags)
        if not text:
            self.find_info.setText("")

    def _on_find_result(self, result):
        n = result.numberOfMatches()
        self.find_info.setText(f"{result.activeMatch()} / {n}" if n else "aucun résultat")

    def _zoom(self, factor):
        tab = self._cur()
        if tab:
            tab.setZoomFactor(1.0 if factor == 0 else max(0.25, min(5.0, tab.zoomFactor() * factor)))
            self.status.showMessage(f"Zoom : {tab.zoomFactor() * 100:.0f} %", 2000)

    # ---- menu contextuel (en français) ------------------------------------
    def context_menu(self, tab, event):
        req = tab.lastContextMenuRequest()
        page = tab.page()
        W = QWebEnginePage.WebAction
        m = QMenu(tab)

        def act(text, slot, enabled=True):
            a = m.addAction(text)
            a.triggered.connect(slot)
            a.setEnabled(enabled)
            return a

        link = req.linkUrl() if req else QUrl()
        if link.isValid() and not link.isEmpty():
            act("Ouvrir le lien dans un nouvel onglet", lambda: self.new_tab(link, tab.private, background=True))
            act("Ouvrir le lien dans un onglet privé", lambda: self.new_tab(link, private=True))
            act("Copier l'adresse du lien", lambda: QApplication.clipboard().setText(link.toString()))
            m.addSeparator()
        if req and req.mediaType() == QWebEngineContextMenuRequest.MediaType.MediaTypeImage:
            media = req.mediaUrl()
            act("Ouvrir l'image dans un nouvel onglet", lambda: self.new_tab(media, tab.private, background=True))
            act("Enregistrer l'image…", lambda: page.triggerAction(W.DownloadImageToDisk))
            act("Copier l'image", lambda: page.triggerAction(W.CopyImageToClipboard))
            act("Copier l'adresse de l'image", lambda: QApplication.clipboard().setText(media.toString()))
            m.addSeparator()
        if req and req.isContentEditable():
            act("Annuler", lambda: page.triggerAction(W.Undo))
            act("Rétablir", lambda: page.triggerAction(W.Redo))
            m.addSeparator()
            act("Couper", lambda: page.triggerAction(W.Cut))
            act("Copier", lambda: page.triggerAction(W.Copy))
            act("Coller", lambda: page.triggerAction(W.Paste))
            act("Tout sélectionner", lambda: page.triggerAction(W.SelectAll))
            m.addSeparator()
        elif req and req.selectedText():
            sel = req.selectedText()
            act("Copier", lambda: page.triggerAction(W.Copy))
            act(f"Rechercher « {short(sel.strip(), 30)} » avec DuckDuckGo",
                lambda: self.new_tab(QUrl(self.settings.search_url + urllib.parse.quote_plus(sel))))
            m.addSeparator()
        if not m.actions():
            act("Page précédente", tab.back, tab.history().canGoBack())
            act("Page suivante", tab.forward, tab.history().canGoForward())
            act("Actualiser", tab.reload)
            m.addSeparator()
            if is_web(tab.url()):
                act("Enregistrer la page (.mhtml)", lambda: self.save_page("mhtml"))
                act("Enregistrer en PDF", lambda: self.save_page("pdf"))
                if tab.is_english or tab.translated:
                    act("Afficher l'original" if tab.translated else "Traduire en français",
                        self.toggle_translation)
                act("Afficher le code source",
                    lambda: self.new_tab(QUrl("view-source:" + tab.url().toString()), tab.private))
                m.addSeparator()
        act("Inspecter", lambda: (self.open_devtools(), page.triggerAction(W.InspectElement)))
        m.popup(event.globalPos())
        event.accept()

    def open_devtools(self):
        tab = self._cur()
        if not tab:
            return
        view = QWebEngineView()
        view.setPage(QWebEnginePage(tab.page().profile(), view))
        tab.page().setDevToolsPage(view.page())
        view.setWindowTitle(f"Outils de développement — {short(tab.title(), 50)}")
        view.resize(1000, 700)
        view.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        view.destroyed.connect(lambda *_: self.devtools.remove(view) if view in self.devtools else None)
        self.devtools.append(view)
        view.show()

    # ---- traduction -------------------------------------------------------
    def _on_load_finished(self, tab, ok):
        tab.translated = False
        tab.is_english = False
        tab.tr_gen += 1
        if tab is self._cur():
            self._update_chrome()
        if not ok or not self.settings.offer_translation or not is_web(tab.url()):
            return
        gen = tab.tr_gen

        def detected(raw):
            try:
                res = json.loads(raw) if isinstance(raw, str) and raw else None
            except ValueError:
                res = None
            if tab.closed or gen != tab.tr_gen or not isinstance(res, list) or len(res) != 2:
                return
            tab.is_english = traduction.looks_english(str(res[0]), str(res[1]))
            if tab is self._cur():
                self._refresh_translate_button()
            if tab.is_english and tab.auto_translate_host == tab.url().host():
                self._translate_tab(tab)

        QTimer.singleShot(400, lambda: not tab.closed and gen == tab.tr_gen and
                          tab.page().runJavaScript(DETECT_SCRIPT, APP_WORLD, detected))

    def _refresh_translate_button(self):
        tab = self._cur()
        show = bool(tab and self.settings.offer_translation and (tab.is_english or tab.translated))
        self.b_translate.setVisible(show)
        if tab:
            self.b_translate.setText("Original" if tab.translated else "Traduire")
            self.b_translate.setToolTip("Revenir au texte d'origine" if tab.translated else
                                        "Traduire la page en français, sur votre ordinateur "
                                        "(aucun texte n'est envoyé sur internet)")

    def toggle_translation(self):
        tab = self._cur()
        if not tab:
            return
        if tab.translated:
            tab.tr_gen += 1
            tab.translated = False
            tab.auto_translate_host = None
            tab.page().runJavaScript("window.__vigieTr && window.__vigieTr.restore()", APP_WORLD)
            self._refresh_translate_button()
            return
        if not traduction.model_installed() and not self._install_model():
            return
        tab.auto_translate_host = tab.url().host()   # les pages suivantes du site aussi
        self._translate_tab(tab)

    def _install_model(self):
        r = QMessageBox.question(
            self, f"{APP} — Traduction",
            "Pour traduire sur votre ordinateur, Vigie doit d'abord télécharger le modèle de "
            f"traduction anglais → français ({traduction.MODEL_SIZE_MB} Mo, une seule fois), "
            "depuis argos-net.com.\n\nEnsuite, les pages sont traduites sans rien envoyer sur internet.\n\n"
            "Télécharger le modèle maintenant ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if r != QMessageBox.StandardButton.Yes:
            return False
        dlg = QProgressDialog("Téléchargement du modèle de traduction…", "Annuler", 0, 100, self)
        dlg.setWindowTitle(APP)
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.setMinimumDuration(0)
        state = {"done": False, "error": None, "cancel": False, "p": (0, 0)}

        def work():
            try:
                traduction.install_model(lambda d, t: state.__setitem__("p", (d, t)),
                                         lambda: state["cancel"])
            except Exception as exc:
                state["error"] = str(exc)
            state["done"] = True

        threading.Thread(target=work, daemon=True).start()
        while not state["done"]:
            d, t = state["p"]
            if t:
                dlg.setValue(int(100 * d / t))
                dlg.setLabelText(f"Téléchargement du modèle de traduction… {fmt_bytes(d)} sur {fmt_bytes(t)}")
            if dlg.wasCanceled():
                state["cancel"] = True
            QApplication.processEvents()
            time.sleep(0.05)
        dlg.close()
        if state["error"]:
            if not state["cancel"]:
                QMessageBox.warning(self, APP, f"Le modèle n'a pas pu être installé :\n{state['error']}")
            return False
        return True

    def _translate_tab(self, tab):
        tab.tr_gen += 1
        gen = tab.tr_gen
        tab.translated = True
        if tab is self._cur():
            self._refresh_translate_button()
            self.status.showMessage("Traduction sur votre ordinateur…")
        tab.page().runJavaScript(_read("scripts", "traduction.js"), APP_WORLD,
                                 lambda _r: self._translate_round(tab, gen, 0))

    def _translate_round(self, tab, gen, rounds):
        if tab.closed or gen != tab.tr_gen:
            return

        def collected(raw):
            if tab.closed or gen != tab.tr_gen:
                return
            try:
                items = json.loads(raw) if isinstance(raw, str) and raw else []
            except ValueError:
                items = []
            if not items:
                if tab is self._cur():
                    self.status.showMessage("Page traduite (sur votre ordinateur).", 4000)
                if rounds < 1000:  # contenu chargé plus tard : un passage de plus
                    QTimer.singleShot(3000, lambda: self._translate_round(tab, gen, 1000))
                return
            ids = [i for i, _ in items]
            texts = [t for _, t in items]
            fut = self.pool.submit(self.translator.translate, texts)
            fut.add_done_callback(
                lambda f: self.sig.translated.emit((tab, rounds), gen,
                                                   list(zip(ids, f.result())) if not f.exception() else None))

        tab.page().runJavaScript("JSON.stringify(window.__vigieTr ? window.__vigieTr.collect(60) : [])", APP_WORLD, collected)

    def _on_translated(self, ref, gen, pairs):
        tab, rounds = ref
        if tab.closed or gen != tab.tr_gen:
            return
        if pairs is None:
            self.status.showMessage("La traduction a échoué.", 6000)
            return
        tab.page().runJavaScript(f"window.__vigieTr && window.__vigieTr.apply({json.dumps(pairs)})",
                                 APP_WORLD, lambda _r: self._translate_round(tab, gen, rounds + 1))

    # ---- mises à jour -----------------------------------------------------
    def _show_update_state(self):
        b = self.b_update
        res = self.settings.pending_update
        if self.updating:
            b.setText("⬆ Mise à jour…")
            b.setToolTip("Installation des mises à jour en cours…")
            dispo = "encours"
        elif miseajour.available(res):
            b.setText("⬆ Mise à jour")
            b.setToolTip("Mises à jour disponibles — cliquez pour les installer :\n"
                         + miseajour.describe(res))
            dispo = "true"
        else:
            b.setText("⬆")
            when = self.settings.last_update_check
            b.setToolTip("Vigie est à jour" + (time.strftime(" (vérifié le %d/%m à %H:%M)",
                                                             time.localtime(when)) if when else "")
                         + " — cliquez pour vérifier maintenant")
            dispo = "false"
        b.setProperty("dispo", dispo)
        b.style().unpolish(b)
        b.style().polish(b)

    def check_updates(self, manual=True):
        if self.updating:
            return
        if manual:
            self.status.showMessage("Recherche des mises à jour…")

        def work():
            try:
                self.sig.update_checked.emit(miseajour.check(), manual)
            except Exception as exc:
                self.sig.update_checked.emit(str(exc), manual)

        threading.Thread(target=work, daemon=True).start()

    def _on_update_checked(self, res, manual):
        self.status.clearMessage()
        if isinstance(res, str):
            if manual:
                QMessageBox.warning(self, APP, "Impossible de vérifier les mises à jour "
                                    f"(connexion internet ?) :\n{res}")
            return
        self.settings.last_update_check = time.time()
        self.settings.pending_update = res
        self.settings.save()
        self._show_update_state()
        if manual:
            if miseajour.available(res):
                self.install_updates()
            else:
                QMessageBox.information(self, APP, "Vigie est à jour.")

    def on_update_button(self):
        if self.updating:
            return
        if miseajour.available(self.settings.pending_update):
            self.install_updates()
        else:
            self.check_updates(manual=True)

    def install_updates(self):
        res = self.settings.pending_update
        r = QMessageBox.question(
            self, f"{APP} — Mise à jour",
            "Mises à jour disponibles :\n\n" + miseajour.describe(res)
            + "\n\nLes installer maintenant ? Vous pouvez continuer à naviguer pendant "
            "l'installation (quelques minutes pour le moteur web).",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes)
        if r != QMessageBox.StandardButton.Yes:
            return
        self.updating = True
        self._show_update_state()
        self.status.showMessage("Installation des mises à jour…")

        def work():
            try:
                self.sig.update_done.emit(miseajour.apply(res))
            except Exception as exc:
                self.sig.update_done.emit(exc)

        threading.Thread(target=work, daemon=True).start()

    def _on_update_done(self, outcome):
        self.updating = False
        self.status.clearMessage()
        if isinstance(outcome, Exception):
            self._show_update_state()
            QMessageBox.warning(self, APP, str(outcome))
            return
        installer = self.settings.pending_update.get("installateur")
        engine = bool(self.settings.pending_update.get("paquets") or self.settings.pending_update.get("code"))
        self.settings.pending_update = {}
        self.settings.last_update_check = time.time()
        self.settings.save()
        self._show_update_state()
        if installer:
            QMessageBox.information(self, f"{APP} — Mise à jour",
                                    f"{outcome}.\n\nVigie va se fermer, s'installer, puis se rouvrir tout seul.")
            miseajour.run_installer(installer)
            self.close()
            return
        if not engine:
            QMessageBox.information(self, APP, f"Mise à jour terminée : {outcome}.")
            return
        r = QMessageBox.question(
            self, f"{APP} — Mise à jour",
            f"Mise à jour terminée : {outcome}.\n\nRedémarrer Vigie maintenant pour l'appliquer ? "
            "Les onglets ouverts (hors onglets privés) seront rouverts.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes)
        if r == QMessageBox.StandardButton.Yes:
            self.restart_urls = [self.tabs.widget(i).url().toString() for i in range(self.tabs.count())
                                 if not self.tabs.widget(i).private and is_web(self.tabs.widget(i).url())]
            self.close()

    # ---- protection, données ---------------------------------------------
    def update_blocklist(self):
        self.status.showMessage("Téléchargement de la liste de blocage…")

        def work():
            try:
                self.sig.blocklist_done.emit(blocage.download())
            except Exception as exc:
                self.sig.blocklist_done.emit(str(exc))

        threading.Thread(target=work, daemon=True).start()

    def _on_blocklist_done(self, res):
        self.status.clearMessage()
        if isinstance(res, int):
            QMessageBox.information(self, APP, f"Liste de blocage à jour : {res:,} domaines.".replace(",", " "))
        else:
            QMessageBox.warning(self, APP, f"La liste n'a pas pu être téléchargée :\n{res}")

    def clear_data_now(self):
        r = QMessageBox.question(self, APP, "Effacer maintenant l'historique, les cookies, le cache et "
                                 "les données des sites ?\n\nVous serez déconnecté des sites.")
        if r == QMessageBox.StandardButton.Yes:
            self._clear_profile(self.profile)
            self.http_allowed.clear()
            self.permission_decisions.clear()
            self.closed_tabs.clear()
            for i in range(self.tabs.count()):
                self.tabs.widget(i).history().clear()
            self.status.showMessage("Données de navigation effacées.", 5000)

    @staticmethod
    def _clear_profile(profile):
        profile.clearHttpCache()
        profile.clearAllVisitedLinks()
        profile.cookieStore().deleteAllCookies()

    def show_protection(self):
        S = self.settings
        tab = self._cur()
        on = lambda b: "activé" if b else "désactivé"  # noqa: E731
        lines = [
            f"Éléments bloqués sur cette page : {tab.interceptor.blocked if tab else 0}",
            "",
            f"HTTPS uniquement : {on(S.https_only)}",
            f"Traqueurs et publicités : {on(S.block_trackers)} "
            f"({blocage.count():,} domaines dans la liste)".replace(",", " "),
            f"Cookies tiers : {'bloqués' if S.block_third_party_cookies else 'autorisés'}",
            f"Publicités YouTube : {'bloquées' if S.block_youtube_ads else 'autorisées'}",
            f"Signal « Ne pas vendre » (GPC) : {on(S.send_gpc)}",
            f"DNS chiffré : {'via ' + S.dns_label() + ', sans repli' if S.secure_dns else 'désactivé (DNS du système)'}",
            "Fenêtres surgissantes : bloquées",
            "WebRTC : l'adresse IP locale n'est pas révélée",
            "Mots de passe : " + (f"retenus, {self.coffre.description}"
                                  if S.remember_passwords else "jamais enregistrés"),
            "Formulaires (adresses, cartes…) : jamais enregistrés",
            f"Traduction : {'sur votre ordinateur' if S.offer_translation else 'désactivée'}"
            f"{'' if traduction.model_installed() else ' (modèle pas encore téléchargé)'}",
            f"Effacement à la fermeture : {on(S.clear_data_on_exit)}",
            "Services Google ou Microsoft (Safe Browsing, SmartScreen, synchronisation) : aucun",
            "Certificats épinglés : " + (", ".join(S.pinned_certificates) or "aucun"),
        ]
        QMessageBox.information(self, f"{APP} — Protection", "\n".join(lines))

    def show_about(self):
        QMessageBox.about(
            self, f"À propos de {APP}",
            f"<h3>{APP} {VERSION}</h3><p>Navigateur web axé sur la vie privée, pour Linux et Windows.</p>"
            f"<p>Moteur : Chromium {qWebEngineChromiumVersion()} (Qt WebEngine), sans service Google.<br>"
            "Traduction : modèle OPUS-MT (Helsinki-NLP, CC-BY 4.0) exécuté sur l'ordinateur.<br>"
            "Liste de blocage : StevenBlack/hosts.</p><p>Licence MIT.</p>")

    def _fill_startup_menu(self):
        m = self.startup_menu
        m.clear()
        pages = self.settings.startup_pages

        def setp(lst):
            self.settings.startup_pages = lst
            self.settings.save()
            self.status.showMessage(f"{len(lst)} page(s) de démarrage.", 4000)

        a = m.addAction("Utiliser les onglets ouverts")
        a.triggered.connect(lambda: setp(list(dict.fromkeys(
            self.tabs.widget(i).url().toString() for i in range(self.tabs.count())
            if not self.tabs.widget(i).private and is_web(self.tabs.widget(i).url())))))
        tab = self._cur()
        a = m.addAction("Ajouter la page actuelle")
        a.setEnabled(bool(tab and not tab.private and is_web(tab.url())))
        a.triggered.connect(lambda: setp(list(dict.fromkeys(pages + [tab.url().toString()]))))
        if pages:
            m.addSeparator()
            for p in pages:
                r = m.addAction(f"Retirer : {short(p, 60)}")
                r.triggered.connect(lambda _=False, p=p: setp([x for x in pages if x != p]))
            m.addSeparator()
            m.addAction("Aucune (nouvel onglet)").triggered.connect(lambda: setp([]))
        else:
            m.addSeparator()
            m.addAction("(aucune : Vigie s'ouvre sur un nouvel onglet)").setEnabled(False)

    # ---- questions du premier lancement -------------------------------------
    def _startup_questions(self):
        self._ask_remember_passwords_once()
        self._offer_tab_import_at_startup()

    # ---- mots de passe ----------------------------------------------------
    def _ask_remember_passwords_once(self):
        """Au premier lancement : demande une seule fois s'il faut retenir les mots de passe."""
        S = self.settings
        if S.password_question_asked:
            return
        S.password_question_asked = True
        if S.remember_passwords or not self.coffre.disponible()[0]:
            S.save()
            return
        dlg = Question(
            self, "Mots de passe", "Voulez-vous que Vigie retienne vos mots de passe ?",
            ["Quand vous vous connectez à un site, Vigie propose d'enregistrer le mot de passe.",
             "À la visite suivante, l'identifiant et le mot de passe sont remplis tout seuls.",
             f"Ils sont rangés {self.coffre.description}, jamais en clair, et jamais enregistrés "
             "dans un onglet privé."],
            "Vous pourrez changer d'avis à tout moment dans le menu ☰ → « Retenir les mots de passe ».",
            "Oui, les retenir", "Non merci")
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.toggles["remember_passwords"].setChecked(True)   # enregistre le réglage et installe le script
        S.save()

    def _passwords_active(self):
        return self.settings.remember_passwords and self.coffre.disponible()[0]

    def _on_remember_passwords_changed(self):
        if self.settings.remember_passwords:
            ok, raison = self.coffre.disponible()
            if not ok:
                QMessageBox.warning(self, APP, "Vigie ne peut pas retenir les mots de passe : "
                                    f"{raison}.\n\nVigie n'enregistre jamais de mot de passe en clair.")
                self.toggles["remember_passwords"].setChecked(False)
                return
        else:
            self.mdp_attente = None
            self.bandeau_mdp.hide()
        self._install_scripts(self.profile)
        for i in range(self.tabs.count()):     # pour que la page actuelle en profite tout de suite
            t = self.tabs.widget(i)
            if not t.private and is_web(t.url()) and self.settings.remember_passwords and t is self._cur():
                t.reload()

    def password_for(self, tab):
        if tab.private or tab.closed or not self._passwords_active():
            return {}
        o = motsdepasse.origine(tab.url().toString())
        if not o or o in self.settings.password_never_sites:
            return {}
        try:
            res = self.coffre.chercher(o)
        except Exception:
            return {}
        if not res:
            return {}
        return {"utilisateur": res[0].get("utilisateur", ""), "mot_de_passe": res[0].get("mot_de_passe", "")}

    def on_password_submitted(self, tab, utilisateur, mdp):
        if tab.private or tab.closed or not mdp or len(mdp) > 1000 or not self._passwords_active():
            return
        o = motsdepasse.origine(tab.url().toString())
        if not o or o in self.settings.password_never_sites:
            return
        utilisateur = (utilisateur or "")[:200]
        attente = tab.pont_mdp.identifiant_attente if tab.pont_mdp else None
        if not utilisateur and attente and attente[0] == o:
            utilisateur = attente[1]
        try:
            existant = self.coffre.existant(o, utilisateur)
        except Exception:
            self.status.showMessage("Le coffre des mots de passe est illisible.", 6000)
            return
        if existant and existant.get("mot_de_passe") == mdp:
            try:
                self.coffre.marquer_utilise(o, utilisateur)
            except Exception:
                pass
            return
        self.mdp_attente = (tab, o, utilisateur, mdp, existant is not None)
        self._sync_password_bar()

    def _sync_password_bar(self):
        a = self.mdp_attente
        if a and a[0] is self._cur():
            self.bandeau_mdp.montrer(a[1], a[2], a[4])
        else:
            self.bandeau_mdp.hide()

    def _on_password_answer(self, reponse):
        a, self.mdp_attente = self.mdp_attente, None
        self.bandeau_mdp.hide()
        if not a:
            return
        _tab, o, utilisateur, mdp, _maj = a
        if reponse == "enregistrer":
            try:
                self.coffre.enregistrer(o, utilisateur, mdp)
                self.status.showMessage(f"Mot de passe enregistré pour {motsdepasse.nom_site(o)}.", 5000)
            except Exception as e:
                QMessageBox.warning(self, APP, f"Le mot de passe n'a pas pu être enregistré ({e}).")
        elif reponse == "jamais":
            self.settings.password_never_sites.append(o)
            self.settings.save()

    def show_passwords(self):
        ok, raison = self.coffre.disponible()
        if not ok:
            QMessageBox.information(self, APP, f"Les mots de passe ne sont pas disponibles : {raison}.")
            return
        try:
            ListeMotsDePasse(self, self.coffre).exec()
        except Exception as e:
            QMessageBox.warning(self, APP, f"Le coffre des mots de passe n'a pas pu être lu ({e}).")

    # ---- import des onglets d'un autre navigateur ---------------------------
    def _offer_tab_import_at_startup(self):
        """Au premier lancement : propose une seule fois les onglets de Chrome, Firefox…
        Ensuite, seulement si l'option « à chaque ouverture » est activée et que de nouveaux sites y sont ouverts."""
        S = self.settings
        if not S.tab_import_first_run_done:
            S.tab_import_first_run_done = True
            S.save()
            self.import_tabs(from_startup=True, first_run=True)
        elif S.offer_tab_import_every_startup:
            self.import_tabs(from_startup=True)

    def import_tabs(self, from_startup=False, first_run=False):
        if self._import_open:
            return
        try:
            sources = import_onglets.trouver_tout()
        except Exception:
            sources = []
        S = self.settings
        keys = import_onglets.cles_sites(sources)
        if from_startup and (not sources or (not first_run and keys <= set(S.tab_import_seen_sites))):
            return
        if sources:
            S.tab_import_seen_sites += sorted(k for k in keys if k not in S.tab_import_seen_sites)
            del S.tab_import_seen_sites[:-1000]
            S.save()
        if not sources:
            QMessageBox.information(
                self, f"{APP} — Importer des onglets",
                "Aucun onglet trouvé dans Chrome, Chromium, Brave, Edge ni Firefox.\n\n"
                "Vigie lit les onglets que ces navigateurs enregistrent sur cet ordinateur "
                "(ceux ouverts en ce moment, ou à leur dernière fermeture).")
            return
        # Onglets déjà ouverts (y compris les pages de démarrage) : proposés décochés.
        already = [self.tabs.widget(i).url().toString() for i in range(self.tabs.count())
                   if not self.tabs.widget(i).private]
        if from_startup:
            already += S.startup_pages
        dlg = FenetreImport(self, sources, from_startup, first_run, S.offer_tab_import_every_startup, already)
        self._import_open = True
        try:
            ok = dlg.exec() == QDialog.DialogCode.Accepted
        finally:
            self._import_open = False
        if dlg.a_chaque_ouverture != S.offer_tab_import_every_startup:
            S.offer_tab_import_every_startup = dlg.a_chaque_ouverture
            S.save()
            if "offer_tab_import_every_startup" in self.toggles:
                self.toggles["offer_tab_import_every_startup"].setChecked(dlg.a_chaque_ouverture)
        if ok:
            self._open_imported_tabs(dlg.selection)

    def _open_imported_tabs(self, tabs):
        if not tabs:
            return
        # Un nouvel onglet vide laissé seul est remplacé par les onglets importés.
        blank = None
        if self.tabs.count() == 1:
            t = self.tabs.widget(0)
            if not t.private and t.url().toString() in ("", HOME):
                blank = t
        if self.tabs.count():
            self.tabs.setCurrentIndex(self.tabs.count() - 1)
        first = None
        for o in tabs:
            t = self.new_tab(QUrl(o.url))
            first = first or t
        self.tabs.setCurrentWidget(first)
        if blank is not None:
            self.close_tab(blank)
        self.status.showMessage(f"{len(tabs)} onglet(s) importé(s).", 5000)

    # ---- fermeture --------------------------------------------------------
    def closeEvent(self, event):
        self.settings.save()
        for v in list(self.devtools):
            v.close()
        if self.settings.clear_data_on_exit and not self._exit_cleanup_done:
            self._exit_cleanup_done = True
            self._clear_profile(self.profile)
        self.timer.stop()
        for i in reversed(range(self.tabs.count())):
            w = self.tabs.widget(i)
            w.closed = True
            w.page().setUrlRequestInterceptor(None)
            self.tabs.removeTab(i)
            w.deleteLater()   # les pages doivent disparaître avant les profils
        self.pool.shutdown(wait=False, cancel_futures=True)
        event.accept()


# --------------------------------------------------------------------------
# Démarrage

DARK = """
QMainWindow, QWidget#barre, QWidget#recherche { background: #1B1E24; color: #E6E8EE; }
QWidget#cadreAdresse { background: #15171C; border: 1px solid #363B46; border-radius: 16px; }
QWidget#cadreAdresse[prive="true"] { border-color: #9B6BFF; }
QLineEdit#adresse { background: transparent; border: none; color: #E6E8EE; padding: 6px 4px;
                    font-size: 14px; selection-background-color: #5AA9E6; }
QLabel#cadenas { color: #8FD18F; }
QToolButton#bouton, QToolButton#plus { color: #D7DAE2; font-size: 17px; padding: 3px 9px; border-radius: 6px; }
QToolButton#bouton:hover, QToolButton#plus:hover, QToolButton#bouclier:hover { background: #2B303A; }
QToolButton#bouton:disabled { color: #5B606C; }
QToolButton#bouton::menu-indicator { image: none; width: 0; }
QToolButton#maj { color: #8A8F9C; font-size: 15px; padding: 3px 8px; border-radius: 6px; }
QToolButton#maj:hover { background: #2B303A; color: #D7DAE2; }
QToolButton#maj[dispo="true"] { color: #2A1A00; background: #F5A623; font-size: 13px; font-weight: 600;
                                padding: 4px 12px; border-radius: 12px; }
QToolButton#maj[dispo="true"]:hover { background: #FFBC45; }
QToolButton#maj[dispo="encours"] { color: #F5A623; font-size: 13px; padding: 4px 10px; }
QToolButton#bouclier { color: #8EC9F2; font-size: 13px; padding: 4px 9px; border-radius: 6px; }
QToolButton#traduire { color: #10283D; background: #5AA9E6; font-size: 13px; font-weight: 600;
                       padding: 4px 12px; border-radius: 12px; }
QTabWidget::pane { border: none; }
QTabBar { background: #1B1E24; }
QTabBar::tab { background: #23262E; color: #BFC3CD; padding: 6px 10px; margin: 0 1px; min-width: 120px;
               max-width: 220px; border-top-left-radius: 8px; border-top-right-radius: 8px; }
QTabBar::tab:selected { background: #2F343F; color: #FFFFFF; }
QTabBar::tab:hover:!selected { background: #2A2E37; }
QStatusBar { background: #1B1E24; color: #A9AEB9; }
QMenu { background: #23262E; color: #E6E8EE; border: 1px solid #363B46; }
QMenu::item:selected { background: #34507A; }
QMenu::item:disabled { color: #6B7080; }
QMenu::separator { height: 1px; background: #363B46; margin: 4px 8px; }
"""


def _dark_palette(app):
    app.setStyle("Fusion")
    p = QPalette()
    C = QPalette.ColorRole
    for role, color in ((C.Window, "#1B1E24"), (C.WindowText, "#E6E8EE"), (C.Base, "#15171C"),
                        (C.AlternateBase, "#23262E"), (C.Text, "#E6E8EE"), (C.Button, "#2B303A"),
                        (C.ButtonText, "#E6E8EE"), (C.Highlight, "#5AA9E6"),
                        (C.HighlightedText, "#0D2033"), (C.ToolTipBase, "#23262E"),
                        (C.ToolTipText, "#E6E8EE"), (C.PlaceholderText, "#868B97"), (C.Link, "#5AA9E6")):
        p.setColor(role, QColor(color))
    p.setColor(QPalette.ColorGroup.Disabled, C.Text, QColor("#6B7080"))
    p.setColor(QPalette.ColorGroup.Disabled, C.ButtonText, QColor("#6B7080"))
    app.setPalette(p)
    app.setStyleSheet(DARK)


def _single_instance(urls, private):
    """Si Vigie tourne déjà, lui confier les adresses et quitter (un seul profil à la fois)."""
    # Dans le dossier d'exécution privé de l'utilisateur (/run/user/…, droits 700) et non
    # dans /tmp, où un autre compte pourrait se faire passer pour Vigie et lire les adresses.
    if os.name == "nt":
        # Windows : canal nommé propre à la session, réservé à l'utilisateur (UserAccessOption).
        name = "vigie-" + re.sub(r"\W", "_", os.environ.get("USERNAME", "utilisateur"))
        if os.environ.get("VIGIE_DOSSIER_TEST"):
            name += "-essai"
    else:
        runtime = os.environ.get("XDG_RUNTIME_DIR")
        if not runtime or not os.path.isdir(runtime) or os.stat(runtime).st_uid != os.getuid():
            runtime = DATA_DIR
        name = os.path.join(runtime, "vigie-essai.sock" if os.environ.get("VIGIE_DOSSIER_TEST") else "vigie.sock")
    sock = QLocalSocket()
    sock.connectToServer(name)
    if sock.waitForConnected(300):
        sock.write(json.dumps({"urls": urls, "prive": private}).encode())
        sock.waitForBytesWritten(1000)
        sock.disconnectFromServer()
        return None
    QLocalServer.removeServer(name)
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    server.listen(name)
    return server


def main():
    if "--verifier" in sys.argv[1:]:
        from .verifier import run
        i = sys.argv.index("--verifier")
        return run(sys.argv[i + 1] if len(sys.argv) > i + 1 else None)
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = chromium_flags(
        os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "").split())
    register_scheme()
    for d in (CONFIG_DIR, DATA_DIR, CACHE_DIR):   # cookies, historique : lisibles par vous seul
        os.makedirs(d, exist_ok=True)
        os.chmod(d, 0o700)
    settings = Settings.load()
    if settings.clear_data_on_exit and os.path.isdir(PROFILE_DIR):
        # Filet de sécurité : on repart d'un profil vierge si la fermeture précédente
        # n'a pas tout effacé.
        shutil.rmtree(PROFILE_DIR, ignore_errors=True)
        shutil.rmtree(os.path.join(CACHE_DIR, "cache"), ignore_errors=True)

    if os.name == "nt":
        # Windows : la barre des tâches regroupe les fenêtres sous l'icône de Vigie.
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("choisnel56.Vigie")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP)
    app.setApplicationDisplayName(APP)
    app.setDesktopFileName("vigie")
    tr = QTranslator(app)
    if tr.load(QLocale("fr_FR"), "qtbase", "_", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(tr)
    icon = resource("icones", "vigie.svg")
    if os.path.exists(icon):
        app.setWindowIcon(QIcon(icon))
    _dark_palette(app)

    urls = [a for a in sys.argv[1:] if not a.startswith("-")]
    private = "--prive" in sys.argv[1:]
    server = _single_instance(urls, private)
    if server is None:
        return 0

    if settings.secure_dns:
        mode = QWebEngineGlobalSettings.DnsMode()
        mode.secureMode = QWebEngineGlobalSettings.SecureDnsMode.SecureOnly
        mode.serverTemplates = [settings.dns_url()]
        if not QWebEngineGlobalSettings.setDnsMode(mode):
            QMessageBox.warning(None, APP, "Le DNS chiffré n'a pas pu être activé : "
                                "vérifiez l'adresse du serveur DNS dans le menu.")

    win = MainWindow(urls, private)

    def incoming():
        conn = server.nextPendingConnection()
        conn.waitForReadyRead(1000)
        try:
            msg = json.loads(bytes(conn.readAll()).decode() or "{}")
        except ValueError:
            msg = {}
        if not isinstance(msg, dict):
            msg = {}
        urls_in = [u for u in msg.get("urls", []) if isinstance(u, str) and u]
        for u in urls_in:
            win.new_tab(win._url_from_input(u), private=bool(msg.get("prive")))
        if not urls_in:
            win.new_tab(QUrl(HOME), private=bool(msg.get("prive")))
        win.showNormal()
        win.raise_()
        win.activateWindow()

    server.newConnection.connect(incoming)
    win.show()
    code = app.exec()
    server.close()
    restart = win.restart_urls
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)  # pages d'abord…
    win.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)  # …puis profils
    clear = win.settings.clear_data_on_exit
    if clear:
        shutil.rmtree(PROFILE_DIR, ignore_errors=True)
        shutil.rmtree(os.path.join(CACHE_DIR, "cache"), ignore_errors=True)
    if restart is not None:
        # Redémarrage après mise à jour : le nouveau processus charge le moteur à jour.
        if getattr(sys, "frozen", False):
            import subprocess
            subprocess.Popen([sys.executable, *restart])
        else:
            os.execv(sys.executable, [sys.executable, "-m", "vigie", *restart])
    return code
