"""Barre d'onglets qui garde tous les onglets visibles.

Les onglets se partagent la largeur de la fenêtre (220 pixels chacun au plus).
Quand ils ne tiennent plus, même réduits à l'icône, des flèches ‹ et › apparaissent
de part et d'autre de la barre pour la faire défiler. Le bouton « + » reste visible.
"""
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QTabBar, QTabWidget, QToolButton, QWidget

LARGEUR_MAX = 220
LARGEUR_MIN = 40      # l'icône du site, avec un peu de marge
ECART = 2             # marge entre deux onglets (feuille de style : margin 0 1px)


class BarreOnglets(QTabBar):
    def __init__(self, onglets):
        super().__init__(onglets)
        self._onglets = onglets

    def largeur_onglet(self) -> int:
        n = max(1, self.count())
        return max(LARGEUR_MIN, min(LARGEUR_MAX, self._onglets.place_onglets() // n - ECART))

    def tabSizeHint(self, index):
        return QSize(self.largeur_onglet(), super().tabSizeHint(index).height())

    def minimumTabSizeHint(self, index):
        return self.tabSizeHint(index)


class Onglets(QTabWidget):
    """QTabWidget avec la barre ci-dessus, les flèches de défilement et le bouton « + »."""

    def __init__(self):
        super().__init__(documentMode=True, tabsClosable=True, movable=True)
        self.setTabBar(BarreOnglets(self))
        bar = self.tabBar()
        bar.setElideMode(Qt.TextElideMode.ElideRight)
        bar.setExpanding(False)

        self.gauche = self._fleche("‹", "Onglets précédents", "ScrollLeftButton")
        self.droite = self._fleche("›", "Onglets suivants", "ScrollRightButton")
        self.plus = QToolButton(text="+", toolTip="Nouvel onglet (Ctrl+T)", autoRaise=True)
        self.plus.setObjectName("plus")
        droite = QWidget()
        lay = QHBoxLayout(droite)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        lay.addWidget(self.droite)
        lay.addWidget(self.plus)
        self.setCornerWidget(self.gauche, Qt.Corner.TopLeftCorner)
        self.setCornerWidget(droite, Qt.Corner.TopRightCorner)

        self.currentChanged.connect(lambda _i: self._plus_tard())
        bar.tabMoved.connect(lambda *_: self._plus_tard())
        self._attente = QTimer(self, singleShot=True, interval=0, timeout=self.mettre_a_jour)

    def _fleche(self, texte, aide, interne):
        b = QToolButton(text=texte, toolTip=aide, autoRaise=True)
        b.setObjectName("fleche")
        b.setVisible(False)
        # Les flèches de Qt sont toutes deux à droite et masquées (largeur nulle) :
        # les nôtres, de chaque côté, actionnent les siennes.
        b.clicked.connect(lambda: self._interne(interne) and self._interne(interne).click())
        b.clicked.connect(self._plus_tard)
        return b

    def _interne(self, nom):
        return self.tabBar().findChild(QToolButton, nom)

    def _largeur_coins(self, avec_fleches):
        largeur = self.plus.sizeHint().width() + 6
        if avec_fleches:
            largeur += self.gauche.sizeHint().width() + self.droite.sizeHint().width() + 4
        return largeur

    def deborde(self) -> bool:
        place = self.width() - self._largeur_coins(False)
        return self.count() * (LARGEUR_MIN + ECART) > place

    def place_onglets(self) -> int:
        return max(0, self.width() - self._largeur_coins(self.deborde()))

    def tabInserted(self, index):
        super().tabInserted(index)
        self._plus_tard()

    def tabRemoved(self, index):
        super().tabRemoved(index)
        self._plus_tard()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.mettre_a_jour()

    def _plus_tard(self):
        self._attente.start()

    def mettre_a_jour(self):
        bar = self.tabBar()
        fleches = self.deborde()
        self.gauche.setVisible(fleches)
        self.droite.setVisible(fleches)
        largeur = bar.largeur_onglet()
        courant = self.currentIndex()
        for i in range(self.count()):
            # Bouton fermer : toujours sur l'onglet actif, sur les autres s'il y a la place.
            bouton = bar.tabButton(i, QTabBar.ButtonPosition.RightSide)
            if bouton:
                bouton.setVisible(i == courant or largeur >= 96)
        bar.setIconSize(bar.iconSize())  # recalcule la taille des onglets
        for b, nom in ((self.gauche, "ScrollLeftButton"), (self.droite, "ScrollRightButton")):
            interne = self._interne(nom)
            b.setEnabled(bool(fleches and interne and interne.isEnabled()))
