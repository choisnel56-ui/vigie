"""Compatibilité avec la connexion Google.

Google refuse les connexions depuis les navigateurs construits sur un moteur Chromium « intégré »
(Qt WebEngine, Electron…) : « Ce navigateur ou cette application ne sont peut-être pas sécurisés ».
Sur ses pages de connexion uniquement, Vigie se présente donc comme Firefox, dans les en-têtes
envoyés et pour les scripts de la page. Partout ailleurs, l'identité reste celle de Chrome.
"""

import datetime
import os

# Pages de connexion Google concernées.
GOOGLE_LOGIN_HOSTS = {"accounts.google.com"}


def is_google_login(host):
    return host.lower() in GOOGLE_LOGIN_HOSTS


def firefox_version():
    """Version courante de Firefox : une tous les 28 jours depuis la 128 (9 juillet 2024)."""
    days = (datetime.date.today() - datetime.date(2024, 7, 9)).days
    return 128 + max(0, days // 28) - 1    # une version de retard : toujours déjà publiée


def platform_token():
    return "Windows NT 10.0; Win64; x64" if os.name == "nt" else "X11; Linux x86_64"


def firefox_ua():
    v = firefox_version()
    return f"Mozilla/5.0 ({platform_token()}; rv:{v}.0) Gecko/20100101 Firefox/{v}.0"


def firefox_script():
    """Script injecté dès la création de chaque page : n'agit que sur les pages de connexion Google."""
    ua = firefox_ua()
    app_version = f"5.0 ({'Windows' if os.name == 'nt' else 'X11'})"   # valeur de Firefox
    plat = "Win32" if os.name == "nt" else "Linux x86_64"
    hosts = ",".join(f"'{h}'" for h in sorted(GOOGLE_LOGIN_HOSTS))
    return f"""(() => {{
  if (![{hosts}].includes(location.hostname)) return;
  const def = (obj, name, value) => {{
    try {{ Object.defineProperty(obj, name, {{get: () => value, configurable: true}}); }} catch (e) {{}}
  }};
  const N = Navigator.prototype;
  def(N, 'userAgent', {ua!r});
  def(N, 'appVersion', {app_version!r});
  def(N, 'platform', {plat!r});
  def(N, 'vendor', '');
  def(N, 'oscpu', {("Windows NT 10.0; Win64; x64" if os.name == "nt" else "Linux x86_64")!r});
  def(N, 'buildID', '20181001000000');
  def(N, 'productSub', '20100101');
  def(N, 'userAgentData', undefined);
  try {{ delete window.chrome; }} catch (e) {{}}
  def(window, 'chrome', undefined);
}})();"""
