# Vigie

Navigateur web pour Linux et Windows axé sur la vie privée. Tout fonctionne sur votre ordinateur :
aucun compte, aucune télémétrie, aucun service Google ou Microsoft.

![Vigie sous Windows](docs/screenshots/vigie.png)

Sur une page en anglais : le bouton **Traduire** apparaît, et le bouclier compte les traqueurs bloqués (ici 8).

![Vigie sur un site en anglais](docs/screenshots/vigie-site.png)

## Protections

- **HTTPS uniquement** : les adresses en `http://` passent en `https://`. Si un site n'a pas
  de version chiffrée, Vigie affiche un avertissement au lieu de basculer en clair.
- **Certificats invalides bloqués** (expiré, mauvais nom, révoqué, non reconnu), avec une page
  d'explication. Un certificat précis peut être « épinglé » dans `reglages.json`.
- **Traqueurs et publicités bloqués** : liste intégrée, plus la liste StevenBlack, téléchargeable
  depuis le menu. Le bouclier indique le nombre d'éléments bloqués sur la page.
- **Cookies tiers bloqués.**
- **Publicités YouTube bloquées.**
- **Signal « Ne pas vendre » (GPC)** envoyé aux sites.
- **DNS chiffré** (DNS-over-HTTPS) **sans repli** sur le DNS de la box. Serveur au choix :
  AdGuard, Quad9, Mullvad, ou le vôtre (par exemple un AdGuard Home sur votre réseau).
- **WebRTC** : votre adresse IP locale n'est pas révélée.
- **Fenêtres surgissantes bloquées.** Micro, caméra, position et notifications sont toujours
  demandés. L'accès aux polices de l'ordinateur, qui sert au pistage, est toujours refusé.
- **Onglets privés** (Ctrl+Maj+N) : rien n'est écrit sur le disque.
- **Tous les onglets visibles** : ils rétrécissent quand la fenêtre est étroite ; s'il y en a trop,
  des flèches ‹ et › de part et d'autre de la barre les font défiler.
- **Effacement des données à la fermeture**, en option.
- **Mots de passe retenus seulement si vous le demandez** (question posée une fois, au premier
  lancement). Ils sont chiffrés et liés à votre session : sous Windows par le système (DPAPI),
  sous Linux dans le trousseau du bureau (GNOME Keyring, KWallet…). Sans trousseau, Vigie n'en
  enregistre aucun : jamais de mot de passe en clair. Jamais dans un onglet privé, seulement sur
  les sites en HTTPS, et l'effacement à la fermeture ne les touche pas. Menu ☰ → « Mots de passe
  enregistrés… » pour les voir et les supprimer.
- **Identité banale** : Vigie se présente comme un Chrome ordinaire sous Linux.

## Reprendre ses onglets

Au premier lancement, Vigie propose d'ouvrir les onglets de Chrome, Chromium, Brave, Edge ou
Firefox (ceux ouverts en ce moment, ou à leur dernière fermeture). Les onglets déjà ouverts et les
doublons sont proposés décochés. Rien n'est envoyé sur internet : Vigie lit seulement les fichiers
de session de ces navigateurs sur l'ordinateur. Par la suite : menu ☰ → « Importer les onglets
d'un autre navigateur… », ou l'option pour le reproposer à chaque ouverture.

## Traduction sur l'ordinateur

Sur une page en anglais, le bouton **Traduire** la traduit en français, sans rien envoyer sur
internet. Au premier usage, Vigie demande l'accord pour télécharger le modèle de traduction
(65 Mo, une seule fois). Une fois une page traduite, les pages suivantes du même site le sont
aussi. Le bouton **Original** rétablit le texte d'origine.

## Installation sous Windows 10 ou 11

Téléchargez `Vigie-Installation-x.y.z.exe` dans la page **Releases** du dépôt, puis lancez-le.
Aucun droit administrateur n'est nécessaire. L'installateur n'est pas signé numériquement, donc
Windows SmartScreen peut afficher un avertissement : cliquez sur « Informations complémentaires »,
puis sur « Exécuter quand même ».

Sous Windows, le bouton de mise à jour installe les nouvelles versions publiées dans les
Releases, après avoir vérifié leur empreinte SHA-256. Le moteur web est fourni avec chaque version.

## Installation sous Linux

```sh
./installer.sh
```

Vigie apparaît ensuite dans le menu des applications. Il est aussi possible de le lancer
directement avec `./lancer-vigie [adresse]`.

## Mises à jour

Le bouton **⬆** de la barre d'outils reste gris quand tout est à jour. Il devient **orange**
(« Mise à jour ») quand il y a quelque chose à installer : nouvelle version de Vigie, correctifs de
sécurité du moteur web (Chromium) ou de la traduction, liste de blocage de plus d'une semaine.
Un clic installe le tout, puis Vigie propose de redémarrer en rouvrant vos onglets.

La vérification se fait une fois par jour au plus (désactivable dans le menu). Elle interroge
pypi.org, le dépôt officiel des composants Python, et le dépôt GitHub de Vigie. Rien n'est
installé sans votre clic.

## Raccourcis

| Touche | Action |
|---|---|
| Ctrl+T / Ctrl+W | Nouvel onglet / fermer l'onglet |
| Ctrl+Maj+N | Nouvel onglet privé |
| Ctrl+Maj+T | Rouvrir l'onglet fermé |
| Ctrl+L, F6 | Barre d'adresse |
| Ctrl+F | Rechercher dans la page |
| Ctrl+S / Ctrl+P | Enregistrer la page / en PDF |
| Ctrl+ + / − / 0 | Zoom |
| F5, F11, F12 | Actualiser, plein écran, outils de développement |

## Fichiers

- Réglages : `~/.config/vigie/reglages.json` (Windows : `%APPDATA%\Vigie`)
- Profil (cookies, cache) : `~/.local/share/vigie` et `~/.cache/vigie` (Windows : `%LOCALAPPDATA%\Vigie`)
- Pages enregistrées : `~/Documents/Pages enregistrées (Vigie)`
- Téléchargements : dossier Téléchargements

Licence MIT. Voir [TIERS.md](TIERS.md) pour les composants tiers.
