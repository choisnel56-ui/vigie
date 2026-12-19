"""Autotest de Vigie : `vigie --verifier [fichier]`.

Démarre le moteur sans fenêtre visible et contrôle les fonctions essentielles. Le compte rendu
est écrit dans le fichier indiqué (le programme Windows n'a pas de console). Code de sortie :
0 si tout va bien, 1 sinon.
"""

import os
import sys
import tempfile
import time


def run(out_path=None):
    lines, results = [], []

    def check(name, ok, detail=""):
        results.append(bool(ok))
        lines.append(f"{'OK   ' if ok else 'ÉCHEC'} {name}" + (f" — {detail}" if detail != "" else ""))

    # Profil de test isolé : ne touche pas aux réglages ni aux données de l'utilisateur.
    tmp = tempfile.mkdtemp(prefix="vigie-verif-")
    for var in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "APPDATA", "LOCALAPPDATA"):
        os.environ[var] = os.path.join(tmp, var)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        _run(check)
    except Exception as exc:  # une exception est un échec, avec son message
        import traceback
        check("Exécution de l'autotest", False, "".join(traceback.format_exception_only(exc)).strip())
        lines.append(traceback.format_exc())
    summary = f"=== {sum(results)} / {len(results)} ==="
    lines.append(summary)
    text = "\n".join(lines) + "\n"
    if out_path:
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(text)
    try:
        sys.stdout.write(text)
    except Exception:
        pass
    return 0 if results and all(results) else 1


def _run(check):
    from PySide6.QtCore import QUrl
    from PySide6.QtWebEngineCore import QWebEngineGlobalSettings
    from PySide6.QtWidgets import QApplication, QMessageBox

    from . import __version__, blocage, navigateur as N, traduction

    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = N.chromium_flags(["--disable-gpu"])
    N.register_scheme()
    app = QApplication.instance() or QApplication([sys.argv[0]])
    for name in ("question", "information", "warning"):   # aucune fenêtre bloquante
        setattr(QMessageBox, name, staticmethod(lambda *a, **k: QMessageBox.StandardButton.No))

    check("Version", bool(__version__), __version__)
    settings = N.Settings.load()
    mode = QWebEngineGlobalSettings.DnsMode()
    mode.secureMode = QWebEngineGlobalSettings.SecureDnsMode.SecureOnly
    mode.serverTemplates = [settings.dns_url()]
    check("DNS chiffré accepté par le moteur", QWebEngineGlobalSettings.setDnsMode(mode), settings.dns_url())

    w = N.MainWindow([])
    w.ask_startup_questions = False    # pas de fenêtre de question pendant l'autotest
    w.show()

    def pump(sec, until=None):
        t = time.time()
        while time.time() - t < sec:
            app.processEvents()
            time.sleep(0.02)
            if until and until():
                return True
        return False

    def js(tab, code):
        box = {}
        tab.page().runJavaScript(code, 0, lambda r: box.setdefault("r", r))
        pump(10, lambda: "r" in box)
        return box.get("r")

    tab = w._cur()
    pump(20, lambda: not tab.page().isLoading() and tab.url().toString() == N.HOME)
    pump(1)
    body = js(tab, "document.body ? document.body.innerText : ''") or ""
    check("Page d'accueil interne", "Vigie" in body, tab.title())
    check("Signal GPC injecté", js(tab, "navigator.globalPrivacyControl === true") is True)
    check("Liste de blocage", blocage.is_blocked("www.google-analytics.com")
          and not blocage.is_blocked("example.com"), f"{blocage.count()} domaines")
    check("Adresse sans https:// complétée", w._url_from_input("example.com").toString() == "https://example.com")
    check("Recherche DuckDuckGo", w._url_from_input("vie privée").host() == "duckduckgo.com")
    try:
        import ctranslate2
        import sentencepiece
        check("Moteur de traduction présent", bool(sentencepiece.SentencePieceProcessor), f"ctranslate2 {ctranslate2.__version__}")
    except Exception as exc:
        check("Moteur de traduction présent", False, exc)
    check("Détection de l'anglais", traduction.looks_english("en", "This is a simple page written in English "
                                                              "for everyone who wants to read it today."))
    try:
        from . import import_onglets
        sources = import_onglets.trouver_tout()
        check("Lecture des onglets des autres navigateurs", True,
              ", ".join(f"{s.nom} : {len(s.onglets)}" for s in sources) or "aucun navigateur trouvé")
    except Exception as exc:
        check("Lecture des onglets des autres navigateurs", False, exc)
    check("Script des mots de passe (pont isolé)", "QWebChannel" in N._qwebchannel_js()
          and "vigieMdp" in N._read("scripts", "motsdepasse.js"))
    ok, raison = w.coffre.disponible()
    check("Rangement chiffré des mots de passe", ok or os.name != "nt", w.coffre.description if ok else raison)
    check("Barre d'onglets : tout tient, sinon flèches", *_essai_onglets(pump))
    for name in ("traduction.js", "youtube-adblock.js"):
        check(f"Script {name}", len(N._read("scripts", name)) > 100)

    # Chargement réel d'un site : moteur, réseau, DNS chiffré et HTTPS uniquement.
    done = {}
    tab.loadFinished.connect(lambda ok: done.setdefault("ok", ok))
    tab.setUrl(QUrl("http://example.com/"))
    pump(40, lambda: "ok" in done and not tab.pending_upgrade)
    pump(1)
    check("Site chargé, passé en HTTPS", tab.url().scheme() == "https" and "Example" in (tab.title() or ""),
          f"{tab.url().toString()} — {tab.title()}")
    sandbox = os.environ.get("QTWEBENGINE_DISABLE_SANDBOX") != "1"
    check("Bac à sable du moteur non désactivé", sandbox)
    w.close()
    pump(1)


def _essai_onglets(pump):
    """12 onglets dans 900 pixels : tous visibles, sans flèches ; 40 dans 600 : flèches."""
    from PySide6.QtWidgets import QWidget
    from .barre_onglets import Onglets
    o = Onglets()
    try:
        for i in range(12):
            o.addTab(QWidget(), f"Onglet {i}")
        o.resize(900, 200)
        o.show()
        pump(0.3)
        bar = o.tabBar()
        tient = all(bar.tabRect(i).right() <= bar.width() for i in range(o.count())) and not o.gauche.isVisible()
        for i in range(28):
            o.addTab(QWidget(), f"Onglet {i + 12}")
        o.resize(600, 200)
        pump(0.3)
        fleches = o.gauche.isVisible() and o.droite.isVisible()
        return tient and fleches, f"{bar.tabRect(0).width()} pixels par onglet à 600 pixels"
    finally:
        o.close()
        o.deleteLater()
