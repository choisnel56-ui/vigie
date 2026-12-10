// Vigie — blocage des publicités YouTube (repris de Rempart, même auteur, licence MIT).
// Injecté au tout début de chaque page (et de chaque cadre), avant les scripts du site.
(() => {
  'use strict';
  if (!/(^|\.)youtube(-nocookie)?\.com$/.test(location.hostname)) return;

  // 1) Retirer les pubs des données du lecteur avant que YouTube ne les lise.
  const AD_KEYS = ['adPlacements', 'adSlots', 'playerAds', 'adBreakHeartbeatParams'];
  const prune = (obj, depth = 0) => {
    if (!obj || typeof obj !== 'object' || depth > 3) return obj;
    try {
      if (Array.isArray(obj)) { obj.forEach(o => prune(o, depth + 1)); return obj; }
      for (const k of AD_KEYS) if (k in obj) delete obj[k];
      if (obj.playerResponse) prune(obj.playerResponse, depth + 1);
      if (obj.response) prune(obj.response, depth + 1);
    } catch (e) { /* objet en lecture seule : on ignore */ }
    return obj;
  };

  const disguise = (fn, original) => {
    try { Object.defineProperty(fn, 'toString', { value: () => original.toString(), configurable: true }); } catch (e) {}
    return fn;
  };

  const nativeParse = JSON.parse;
  JSON.parse = disguise(function (...args) { return prune(nativeParse.apply(this, args)); }, nativeParse);

  const nativeJson = Response.prototype.json;
  Response.prototype.json = disguise(function (...args) {
    return nativeJson.apply(this, args).then(r => prune(r));
  }, nativeJson);

  for (const name of ['ytInitialPlayerResponse']) {
    let value;
    try {
      Object.defineProperty(window, name, {
        configurable: true,
        get: () => value,
        set: v => { value = prune(v); },
      });
    } catch (e) {}
  }

  // 2) Masquer les encarts publicitaires (accueil, résultats, à côté de la vidéo).
  const css = `
    ytd-ad-slot-renderer, ytd-in-feed-ad-layout-renderer, ytd-promoted-sparkles-web-renderer,
    ytd-promoted-video-renderer, ytd-display-ad-renderer, ytd-banner-promo-renderer,
    ytd-statement-banner-renderer, ytd-player-legacy-desktop-watch-ads-renderer,
    ytd-engagement-panel-section-list-renderer[target-id="engagement-panel-ads"],
    ytd-rich-item-renderer:has(ytd-ad-slot-renderer), ytd-rich-section-renderer:has(ytd-statement-banner-renderer),
    ytd-search-pyv-renderer, ytd-merch-shelf-renderer, ytd-companion-slot-renderer,
    #masthead-ad, #player-ads, .ytp-ad-overlay-container, .ytp-ad-message-container,
    .ytd-mealbar-promo-renderer, ytm-promoted-sparkles-web-renderer, ad-slot-renderer
    { display: none !important; }`;
  const addCss = () => {
    try {
      const sheet = new CSSStyleSheet();
      sheet.replaceSync(css);
      document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
    } catch (e) {
      const style = document.createElement('style');
      style.textContent = css;
      (document.head || document.documentElement).appendChild(style);
    }
  };
  if (document.documentElement) addCss(); else document.addEventListener('DOMContentLoaded', addCss);

  // 3) Filet de sécurité : si une pub passe quand même, on la coupe et on la saute.
  let mutedByUs = null; // le lecteur sert à la fois à la pub et à la vidéo : on rend le son ensuite
  setInterval(() => {
    const player = document.querySelector('.html5-video-player.ad-showing, .html5-video-player.ad-interrupting');
    if (!player) {
      if (mutedByUs) { mutedByUs.muted = false; mutedByUs = null; }
      return;
    }
    const video = player.querySelector('video');
    if (video) {
      if (!video.muted) { video.muted = true; mutedByUs = video; }
      if (isFinite(video.duration) && video.duration > 0) video.currentTime = video.duration;
    }
    const skip = document.querySelector('.ytp-skip-ad-button, .ytp-ad-skip-button, .ytp-ad-skip-button-modern');
    if (skip) skip.click();
  }, 250);
})();
