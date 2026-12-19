"""Fenêtres des mots de passe : question du premier lancement, liste des mots de passe enregistrés,
et bandeau « Enregistrer le mot de passe ? »."""

from html import escape

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .fenetre_import import STYLE
from .motsdepasse import nom_site


class Question(QDialog):
    """Question Oui/Non aux couleurs de Vigie, avec quelques points d'explication."""

    def __init__(self, parent, titre, question, details, note, oui, non):
        super().__init__(parent)
        self.setWindowTitle(f"Vigie — {titre}")
        self.setStyleSheet(STYLE)
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(10)
        q = QLabel(question, objectName="titre")
        q.setWordWrap(True)
        lay.addWidget(q)
        for d in details:
            ligne = QHBoxLayout()
            coche = QLabel("✓")
            coche.setStyleSheet("color: #5AA9E6; font-weight: 700;")
            coche.setAlignment(Qt.AlignmentFlag.AlignTop)
            texte = QLabel(d)
            texte.setWordWrap(True)
            ligne.addWidget(coche)
            ligne.addWidget(texte, 1)
            lay.addLayout(ligne)
        if note:
            n = QLabel(note, objectName="note")
            n.setWordWrap(True)
            lay.addSpacing(4)
            lay.addWidget(n)
        boutons = QHBoxLayout()
        boutons.addStretch(1)
        b_non = QPushButton(non)
        b_non.clicked.connect(self.reject)
        b_oui = QPushButton(oui, objectName="accent")
        b_oui.setDefault(True)
        b_oui.clicked.connect(self.accept)
        boutons.addWidget(b_non)
        boutons.addWidget(b_oui)
        lay.addSpacing(6)
        lay.addLayout(boutons)


class ListeMotsDePasse(QDialog):
    """Mots de passe enregistrés : voir les sites et identifiants, en supprimer."""

    def __init__(self, parent, coffre):
        super().__init__(parent)
        self.coffre = coffre
        self.setWindowTitle("Vigie — Mots de passe enregistrés")
        self.setStyleSheet(STYLE)
        self.resize(620, 460)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(10)
        lay.addWidget(QLabel("Mots de passe enregistrés", objectName="titre"))
        info = QLabel(f"Ils sont rangés {coffre.description}. Les mots de passe eux-mêmes ne sont "
                      "jamais affichés ici.", objectName="note")
        info.setWordWrap(True)
        lay.addWidget(info)
        self.arbre = QTreeWidget()
        self.arbre.setColumnCount(2)
        self.arbre.setHeaderLabels(["Site", "Identifiant"])
        self.arbre.setRootIsDecorated(False)
        self.arbre.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.arbre.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.arbre.setStyleSheet("QHeaderView::section { background: #23262E; color: #BFC3CD; "
                                 "border: none; padding: 4px 6px; }")
        lay.addWidget(self.arbre, 1)
        boutons = QHBoxLayout()
        self.b_suppr = QPushButton("Supprimer")
        self.b_suppr.clicked.connect(self._supprimer)
        self.b_tout = QPushButton("Tout supprimer")
        self.b_tout.clicked.connect(self._tout_supprimer)
        fermer = QPushButton("Fermer", objectName="accent")
        fermer.clicked.connect(self.accept)
        boutons.addWidget(self.b_suppr)
        boutons.addWidget(self.b_tout)
        boutons.addStretch(1)
        boutons.addWidget(fermer)
        lay.addLayout(boutons)
        self.arbre.itemSelectionChanged.connect(self._etat)
        self._remplir()

    def _remplir(self):
        self.arbre.clear()
        for orig, util in self.coffre.lister():
            it = QTreeWidgetItem(self.arbre, [nom_site(orig), util or "(sans identifiant)"])
            it.setToolTip(0, orig)
            it.setData(0, Qt.ItemDataRole.UserRole, (orig, util))
        if not self.arbre.topLevelItemCount():
            QTreeWidgetItem(self.arbre, ["Aucun mot de passe enregistré.", ""]).setFlags(Qt.ItemFlag.NoItemFlags)
        self._etat()

    def _etat(self):
        vide = not self.coffre.lister()
        self.b_tout.setEnabled(not vide)
        self.b_suppr.setEnabled(not vide and bool(self.arbre.selectedItems()))

    def _supprimer(self):
        for it in self.arbre.selectedItems():
            orig, util = it.data(0, Qt.ItemDataRole.UserRole)
            self.coffre.supprimer(orig, util)
        self._remplir()

    def _tout_supprimer(self):
        r = QMessageBox.question(self, "Vigie", "Supprimer tous les mots de passe enregistrés ?\n\n"
                                 "Cette suppression est définitive.")
        if r == QMessageBox.StandardButton.Yes:
            self.coffre.tout_supprimer()
            self._remplir()


class BandeauMdp(QWidget):
    """Bandeau sous la barre d'adresse : « Enregistrer le mot de passe pour exemple.fr ? »"""
    reponse = Signal(str)   # "enregistrer", "jamais", "plus-tard"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("bandeauMdp")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("""
            QWidget#bandeauMdp { background: #22324A; border-bottom: 1px solid #34507A; }
            QLabel { color: #E6E8EE; }
            QPushButton { background: #2B303A; color: #E6E8EE; border: 1px solid #3F4757; border-radius: 7px;
                          padding: 4px 12px; }
            QPushButton:hover { background: #343A46; }
            QPushButton#accent { background: #5AA9E6; color: #10283D; border: none; font-weight: 600; }
            QPushButton#accent:hover { background: #74B9EE; }""")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 6, 12, 6)
        cle = QLabel("🔑")
        self.texte = QLabel()
        lay.addWidget(cle)
        lay.addWidget(self.texte, 1)
        self.b_oui = QPushButton(objectName="accent")
        b_plus_tard = QPushButton("Pas maintenant")
        self.b_jamais = QPushButton("Jamais pour ce site")
        for b, r in ((self.b_oui, "enregistrer"), (b_plus_tard, "plus-tard"), (self.b_jamais, "jamais")):
            b.clicked.connect(lambda _=False, r=r: self.reponse.emit(r))
        lay.addWidget(self.b_oui)
        lay.addWidget(b_plus_tard)
        lay.addWidget(self.b_jamais)
        self.hide()

    def montrer(self, orig, utilisateur, mise_a_jour):
        qui = f" (identifiant : {escape(utilisateur)})" if utilisateur else ""
        if mise_a_jour:
            self.texte.setText(f"Mettre à jour le mot de passe enregistré pour <b>{escape(nom_site(orig))}</b>{qui} ?")
            self.b_oui.setText("Mettre à jour")
        else:
            self.texte.setText(f"Enregistrer le mot de passe pour <b>{escape(nom_site(orig))}</b>{qui} ?")
            self.b_oui.setText("Enregistrer")
        self.b_jamais.setVisible(not mise_a_jour)
        self.show()
