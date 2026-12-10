# Composants tiers

| Composant | Rôle | Licence |
|---|---|---|
| Qt / Qt WebEngine (PySide6) | Interface et moteur web (Chromium) | LGPL v3 |
| CTranslate2 | Exécution du modèle de traduction | MIT |
| SentencePiece | Découpage du texte pour la traduction | Apache 2.0 |
| Modèle OPUS-MT en→fr (Helsinki-NLP), via Argos Translate | Traduction anglais → français | CC-BY 4.0 |
| Liste StevenBlack/hosts | Domaines de publicité et de pistage (mise à jour à la demande) | MIT |

Le modèle de traduction n'est pas inclus : Vigie le télécharge une fois, avec votre accord,
et vérifie son empreinte SHA-256 avant de l'installer.
