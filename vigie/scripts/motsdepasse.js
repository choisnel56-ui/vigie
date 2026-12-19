// Vigie — mots de passe : repère les connexions et remplit les champs des sites déjà enregistrés.
// Tourne dans un monde JavaScript isolé : les scripts du site ne voient ni ce code ni le pont vers Vigie.
// Vigie décide seule du site concerné (d'après l'adresse de la page), jamais d'après ce script.
(function () {
  if (window.__vigieMdp || typeof qt === "undefined" || !qt.webChannelTransport) return;
  window.__vigieMdp = true;

  new QWebChannel(qt.webChannelTransport, function (canal) {
    var pont = canal.objects.vigieMdp;
    if (!pont) return;

    function visible(el) {
      if (!el || el.disabled || el.readOnly || el.type === "hidden") return false;
      var r = el.getBoundingClientRect();
      return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== "hidden";
    }
    function champsMdp(racine) {
      return Array.prototype.filter.call(
        (racine || document).querySelectorAll('input[type="password"]'), visible);
    }
    function estTexte(el) {
      return el.tagName === "INPUT" && /^(text|email|tel|)$/i.test(el.getAttribute("type") || "");
    }
    function champIdentifiant(pw) {
      var portee = (pw && pw.form) || document;
      var champs = Array.prototype.filter.call(portee.querySelectorAll("input"),
        function (i) { return estTexte(i) && visible(i); });
      var avant = null;
      champs.forEach(function (i) {
        if (!pw || (i.compareDocumentPosition(pw) & Node.DOCUMENT_POSITION_FOLLOWING)) avant = i;
      });
      return avant || champs.filter(function (i) {
        return /user|mail|login|ident|compte|account/i.test(
          (i.name || "") + (i.id || "") + (i.getAttribute("autocomplete") || ""));
      })[0] || null;
    }

    // ---- enregistrement : au moment où l'utilisateur valide ----
    var dernierEnvoi = "";
    function envoyer(pw) {
      if (!pw || !pw.value) return;
      var u = champIdentifiant(pw);
      var cle = (u ? u.value : "") + "\u0000" + pw.value;
      if (cle === dernierEnvoi) return;
      dernierEnvoi = cle;
      pont.soumis(u ? u.value : "", pw.value);
    }
    document.addEventListener("submit", function (e) {
      envoyer(champsMdp(e.target)[0]);
    }, true);
    document.addEventListener("click", function (e) {
      var b = e.target && e.target.closest &&
        e.target.closest('button, input[type="submit"], input[type="button"], [role="button"]');
      if (!b) return;
      var pws = champsMdp(b.form || document);
      if (b.form || pws.length === 1) envoyer(pws[0]);
    }, true);
    document.addEventListener("keydown", function (e) {
      var t = e.target;
      if (e.key === "Enter" && t && t.type === "password") envoyer(t);
    }, true);
    // Connexion en deux étapes (identifiant, puis mot de passe sur une autre page) :
    // Vigie garde l'identifiant en mémoire, le temps de la connexion.
    document.addEventListener("change", function (e) {
      var t = e.target;
      if (t && estTexte(t) && t.value && !champsMdp().length) pont.identifiant(t.value);
    }, true);

    // ---- remplissage ----
    function poser(champ, valeur) {
      var setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
      setter.call(champ, valeur);
      champ.dispatchEvent(new Event("input", { bubbles: true }));
      champ.dispatchEvent(new Event("change", { bubbles: true }));
    }
    var fini = false, enCours = false;
    function essayer() {
      if (fini || enCours) return;
      var pws = champsMdp();
      var seul = null;
      if (!pws.length) {
        // Première étape d'une connexion en deux temps : seulement l'identifiant.
        var ids = Array.prototype.filter.call(
          document.querySelectorAll('input[autocomplete~="username"], input[type="email"]'), visible);
        if (ids.length !== 1) return;
        seul = ids[0];
      } else if (pws.length !== 1) {
        return;   // création de compte ou changement de mot de passe : on ne remplit pas
      }
      enCours = true;
      pont.demander(function (c) {
        enCours = false;
        if (fini || !c || !c.mot_de_passe && !c.utilisateur) return;
        if (seul) {
          if (!seul.value && c.utilisateur) { poser(seul, c.utilisateur); fini = true; }
          return;
        }
        var pw = champsMdp()[0];
        if (!pw || pw.value) { fini = true; return; }   // l'utilisateur a déjà commencé à taper
        var u = champIdentifiant(pw);
        if (u && !u.value && c.utilisateur) poser(u, c.utilisateur);
        if (!u || !u.value || u.value === c.utilisateur) poser(pw, c.mot_de_passe);
        fini = true;
      });
    }
    essayer();
    // Les pages modernes ajoutent souvent le formulaire après coup : on surveille 20 secondes.
    var attente = null;
    var obs = new MutationObserver(function () {
      if (fini) { obs.disconnect(); return; }
      clearTimeout(attente);
      attente = setTimeout(essayer, 150);
    });
    obs.observe(document.documentElement, { childList: true, subtree: true });
    setTimeout(function () { obs.disconnect(); }, 20000);
  });
})();
