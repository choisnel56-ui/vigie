// Vigie — aide à la traduction de page (injecté seulement quand on traduit).
// Le texte est traduit sur l'ordinateur ; ce script ne fait que le collecter
// (collect), poser la traduction (apply) et remettre l'original (restore).
(() => {
  if (window.__vigieTr) return;
  const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'CODE', 'PRE', 'TEXTAREA', 'SVG', 'MATH', 'KBD',
    'SAMP', 'VAR', 'TEMPLATE', 'IFRAME', 'CANVAS', 'INPUT', 'SELECT', 'OPTION', 'HEAD', 'TITLE']);
  const ATTRS = ['placeholder', 'title', 'alt', 'aria-label'];
  const hasWords = (t) => /\p{L}{2}/u.test(t);
  const items = [];                 // id -> { node } ou { el, attr }
  const originals = new Map();      // nœud texte -> texte d'origine
  const attrOriginals = [];         // [élément, attribut, valeur d'origine]
  const done = new WeakSet();       // nœuds déjà traduits
  const doneAttr = new WeakMap();

  function skipped(el) {
    for (let e = el; e && e !== document.documentElement; e = e.parentElement) {
      if (SKIP.has(e.tagName) || e.isContentEditable) return true;
      if (e.getAttribute('translate') === 'no' || e.classList.contains('notranslate')) return true;
    }
    return false;
  }

  // Rend jusqu'à `max` textes non encore traduits : [[id, texte], …]
  function collect(max) {
    const out = [];
    if (!document.body) return out;
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    let n;
    while ((n = walker.nextNode()) && out.length < max) {
      if (done.has(n) || !hasWords(n.nodeValue) || n.nodeValue.length > 5000) continue;
      if (skipped(n.parentElement)) { done.add(n); continue; }
      done.add(n);
      items.push({ node: n });
      out.push([items.length - 1, n.nodeValue]);
    }
    if (out.length < max) {
      for (const el of document.body.querySelectorAll('[placeholder],[title],[alt],[aria-label]')) {
        if (out.length >= max) break;
        if (skipped(el)) continue;
        const seen = doneAttr.get(el) || new Set();
        for (const a of ATTRS) {
          const v = el.getAttribute(a);
          if (!v || seen.has(a) || !hasWords(v)) continue;
          seen.add(a);
          items.push({ el, attr: a });
          out.push([items.length - 1, v]);
        }
        doneAttr.set(el, seen);
      }
    }
    return out;
  }

  function apply(pairs) {
    for (const [id, text] of pairs) {
      const it = items[id];
      if (!it || typeof text !== 'string') continue;
      if (it.node) {
        if (!originals.has(it.node)) originals.set(it.node, it.node.nodeValue);
        it.node.nodeValue = text;
      } else {
        attrOriginals.push([it.el, it.attr, it.el.getAttribute(it.attr)]);
        it.el.setAttribute(it.attr, text);
      }
    }
    return true;
  }

  function restore() {
    for (const [node, text] of originals) node.nodeValue = text;
    for (const [el, attr, v] of attrOriginals) el.setAttribute(attr, v);
    delete window.__vigieTr;
    return true;
  }

  window.__vigieTr = { collect, apply, restore };
})();
