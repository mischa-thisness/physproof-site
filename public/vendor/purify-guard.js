// Fail-closed guard for the self-hosted DOMPurify used by /argon.
// Loaded with `defer` after /vendor/purify.min.js and before /vendor/argon.js (deferred scripts run
// in document order). argon.js falls back to a bypassable regex sanitiser whenever `DOMPurify` is
// undefined, so this file makes sure it never is:
//   1. If DOMPurify did not load or is unsupported, install a stub whose sanitize() returns '' so
//      no corpus SVG is rendered at all.
//   2. argon.js re-parses sanitised SVG that contains <style> as XML (DOMParser image/svg+xml) and
//      serialises it again before innerHTML. For that case, repeat the XML round trip here and run
//      DOMPurify over the resulting tree in place, so markup that only appears after the round
//      trip is removed before argon.js sees it.
// Hand-maintained site file (not generated); kept in step with scripts/build-visualizers.mjs.
(function () {
  'use strict';
  var SVG_NS = 'http://www.w3.org/2000/svg';

  function failClosed(reason) {
    if (window.console && console.warn) {
      console.warn('[physproof] DOMPurify unavailable (' + reason + '); SVG previews are disabled.');
    }
    window.DOMPurify = {
      sanitize: function () { return ''; },
      isSupported: false,
      removed: [],
    };
  }

  var purify = window.DOMPurify;
  if (!purify || typeof purify.sanitize !== 'function') {
    failClosed('not loaded');
    return;
  }
  if (purify.isSupported === false) {
    failClosed('unsupported browser');
    return;
  }

  var sanitize = purify.sanitize.bind(purify);

  function wantsSvg(cfg) {
    return !!(cfg && cfg.USE_PROFILES && cfg.USE_PROFILES.svg);
  }

  purify.sanitize = function (dirty, cfg) {
    var clean = sanitize(dirty, cfg);
    if (!wantsSvg(cfg) || typeof clean !== 'string' || clean.indexOf('<style') === -1) return clean;
    try {
      // HTML serialisation drops the implicit SVG namespace; restore it so the XML parse yields
      // SVG elements rather than null-namespace ones.
      var xml = clean.replace(/^(\s*<svg)(?![^>]*\sxmlns=)/i, '$1 xmlns="' + SVG_NS + '"');
      var doc = new DOMParser().parseFromString(xml, 'image/svg+xml');
      var root = doc.documentElement;
      if (!root || doc.querySelector('parsererror') || root.namespaceURI !== SVG_NS) return '';
      var cfgInPlace = {};
      for (var k in cfg) if (Object.prototype.hasOwnProperty.call(cfg, k)) cfgInPlace[k] = cfg[k];
      cfgInPlace.IN_PLACE = true;
      sanitize(root, cfgInPlace);
      // If DOMPurify removed the root itself, the detached node still holds its children.
      if (root.parentNode !== doc) return '';
      return new XMLSerializer().serializeToString(root);
    } catch (e) {
      return '';
    }
  };
})();
