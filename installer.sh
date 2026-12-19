#!/bin/sh
# Installe Vigie pour l'utilisateur courant (aucun droit administrateur requis).
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"

echo "→ Environnement Python (environ 400 Mo, une seule fois)…"
if ! python3 -c "import ensurepip" 2>/dev/null; then
  echo "✗ Il manque le module Python « venv »."
  echo "  Sous Debian ou Ubuntu, installez-le puis relancez ./installer.sh :"
  echo "    sudo apt install python3-venv"
  exit 1
fi
python3 -m venv "$DIR/.venv"
"$DIR/.venv/bin/pip" install --quiet --upgrade pip
"$DIR/.venv/bin/pip" install --quiet --upgrade -r "$DIR/requirements.txt"
chmod +x "$DIR/lancer-vigie"

echo "→ Icône et entrée du menu…"
mkdir -p "$HOME/.local/share/icons/hicolor/scalable/apps" "$HOME/.local/share/applications"
cp "$DIR/icones/vigie.svg" "$HOME/.local/share/icons/hicolor/scalable/apps/vigie.svg"
cat > "$HOME/.local/share/applications/vigie.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Vigie
GenericName=Navigateur web
Comment=Naviguer sur internet en protégeant votre vie privée
Exec="$DIR/lancer-vigie" %U
Icon=vigie
Terminal=false
Categories=Network;WebBrowser;
MimeType=text/html;x-scheme-handler/http;x-scheme-handler/https;
StartupWMClass=Vigie
Actions=prive;

[Desktop Action prive]
Name=Nouvel onglet privé
Exec="$DIR/lancer-vigie" --prive
EOF
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
echo "✓ Vigie est installé : cherchez « Vigie » dans le menu des applications."
echo "  Pour en faire le navigateur par défaut :"
echo "    xdg-settings set default-web-browser vigie.desktop"
