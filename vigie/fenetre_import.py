"""Fenêtre « Importer les onglets » : choix des onglets de Chrome, Firefox… à ouvrir dans Vigie."""

from urllib.parse import urlsplit

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from .import_onglets import cle_meme_onglet

STYLE = """
QDialog { background: #1B1E24; color: #E6E8EE; }
QLabel { color: #E6E8EE; }
QLabel#titre { font-size: 17px; font-weight: 600; }
QLabel#note { color: #A9AEB9; }
QTreeWidget { background: #15171C; color: #E6E8EE; border: 1px solid #363B46; border-radius: 8px;
              padding: 4px; outline: none; }
QTreeWidget::item { padding: 3px 2px; }
QTreeWidget::item:selected { background: #2B303A; color: #FFFFFF; }
QCheckBox { color: #D7DAE2; }
QPushButton { background: #2B303A; color: #E6E8EE; border: 1px solid #363B46; border-radius: 8px;
              padding: 6px 16px; }
QPushButton:hover { background: #343A46; }
QPushButton#accent { background: #5AA9E6; color: #10283D; border: none; font-weight: 600; }
QPushButton#accent:hover { background: #74B9EE; }
QPushButton#accent:disabled { background: #34507A; color: #8A93A3; }
"""


class FenetreImport(QDialog):
    def __init__(self, parent, sources, au_demarrage, premier_lancement, a_chaque_ouverture, deja_ouverts):
        super().__init__(parent)
        self.setWindowTitle("Vigie — Importer des onglets")
        self.setStyleSheet(STYLE)
        self.resize(720, 560)
        self.selection = []
        deja = {k for k in (cle_meme_onglet(u) for u in deja_ouverts) if k}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(10)
        titre = QLabel("Reprendre vos onglets dans Vigie ?" if au_demarrage else "Importer des onglets",
                       objectName="titre")
        lay.addWidget(titre)
        noms = ", ".join(s.nom for s in sources)
        texte = QLabel(f"Vigie a trouvé des onglets ouverts dans {noms}. "
                       "Cochez ceux que vous voulez ouvrir ici. Rien n'est envoyé sur internet : "
                       "Vigie lit seulement les fichiers de ces navigateurs sur cet ordinateur.")
        texte.setWordWrap(True)
        lay.addWidget(texte)

        self.arbre = QTreeWidget()
        self.arbre.setColumnCount(2)
        self.arbre.setHeaderHidden(True)
        self.arbre.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.arbre.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.arbre.header().setStretchLastSection(False)
        vus = set()
        for s in sources:
            groupe = QTreeWidgetItem(self.arbre, [f"{s.nom} — {len(s.onglets)} onglet{'s' if len(s.onglets) > 1 else ''}"])
            groupe.setFlags(groupe.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate)
            f = groupe.font(0)
            f.setBold(True)
            groupe.setFont(0, f)
            for o in s.onglets:
                cle = cle_meme_onglet(o.url)
                note = ""
                if cle in deja:
                    note = "déjà ouvert dans Vigie"
                elif cle in vus:
                    note = "en double dans la liste"
                vus.add(cle)
                item = QTreeWidgetItem(groupe, [o.titre, note])
                item.setToolTip(0, o.url)
                item.setData(0, Qt.ItemDataRole.UserRole, o)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(0, Qt.CheckState.Unchecked if note else Qt.CheckState.Checked)
                item.setForeground(1, Qt.GlobalColor.gray)
                hote = urlsplit(o.url).hostname or ""
                if hote and o.titre != o.url:
                    item.setText(0, f"{o.titre}  ·  {hote.removeprefix('www.')}")
            groupe.setExpanded(True)
        self.arbre.itemChanged.connect(self._compter)
        lay.addWidget(self.arbre, 1)

        if premier_lancement:
            note = QLabel("Cette question n'est posée qu'une fois. Vous pourrez importer vos onglets "
                          "plus tard depuis le menu ☰ → « Importer les onglets d'un autre navigateur… ».",
                          objectName="note")
            note.setWordWrap(True)
            lay.addWidget(note)
        self.case = QCheckBox("Me le reproposer à chaque ouverture (quand de nouveaux sites y sont ouverts)")
        self.case.setChecked(a_chaque_ouverture)
        lay.addWidget(self.case)

        boutons = QHBoxLayout()
        boutons.addStretch(1)
        non = QPushButton("Pas maintenant" if au_demarrage else "Annuler")
        non.clicked.connect(self.reject)
        self.oui = QPushButton(objectName="accent")
        self.oui.setDefault(True)
        self.oui.clicked.connect(self._valider)
        boutons.addWidget(non)
        boutons.addWidget(self.oui)
        lay.addLayout(boutons)
        self._compter()

    def _coches(self):
        res = []
        for i in range(self.arbre.topLevelItemCount()):
            g = self.arbre.topLevelItem(i)
            for j in range(g.childCount()):
                it = g.child(j)
                if it.checkState(0) == Qt.CheckState.Checked:
                    res.append(it.data(0, Qt.ItemDataRole.UserRole))
        return res

    def _compter(self, *_):
        n = len(self._coches())
        self.oui.setText(f"Ouvrir {n} onglet{'s' if n > 1 else ''}" if n else "Ouvrir")
        self.oui.setEnabled(n > 0)

    def _valider(self):
        self.selection = self._coches()
        self.accept()

    @property
    def a_chaque_ouverture(self):
        return self.case.isChecked()
