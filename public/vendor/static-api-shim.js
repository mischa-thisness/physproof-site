// Zero-KV static API shim for PhysProof v2 (/atlas and /argon).
// Intercepts /api/file?path=... and resolves Lean 4 sources directly from
// pre-sharded static CDN chunks (/data/lean-path-shards.json + chunk-XX.json),
// and caches archived /api/state polls so static exhibition mode stays instant.
(function () {
  var origFetch = window.fetch.bind(window);
  var shardMapPromise = null;
  var chunkCache = new Map();
  var stateCache = null;

  function getShardMap() {
    if (!shardMapPromise) {
      shardMapPromise = origFetch('/data/lean-path-shards.json')
        .then(function (r) { return r.ok ? r.json() : {}; })
        .catch(function () { return {}; });
    }
    return shardMapPromise;
  }

  function getChunk(sid) {
    if (!chunkCache.has(sid)) {
      var p = origFetch('/data/lean-chunks/chunk-' + sid + '.json')
        .then(function (r) { return r.ok ? r.json() : {}; })
        .catch(function () { return {}; });
      chunkCache.set(sid, p);
    }
    return chunkCache.get(sid);
  }

  window.fetch = function (input, init) {
    try {
      var urlStr = typeof input === 'string' ? input : (input && input.url ? input.url : '');
      var u = new URL(urlStr, window.location.origin);

      if (u.origin === window.location.origin && u.pathname === '/api/file') {
        var reqPath = (u.searchParams.get('path') || '').replace(/^\/+/, '').replace(/\\/g, '/');
        return getShardMap().then(function (map) {
          var sid = map[reqPath];
          if (!sid && !reqPath.startsWith('PhysProof/')) {
            sid = map['PhysProof/' + reqPath];
            if (sid) reqPath = 'PhysProof/' + reqPath;
          }
          if (!sid) {
            return new Response(
              JSON.stringify({ error: 'File not present in static snapshot', path: reqPath }),
              { status: 404, headers: { 'Content-Type': 'application/json' } }
            );
          }
          return getChunk(sid).then(function (chunk) {
            var content = chunk[reqPath];
            if (typeof content !== 'string') {
              return new Response(
                JSON.stringify({ error: 'Chunk entry missing', path: reqPath }),
                { status: 404, headers: { 'Content-Type': 'application/json' } }
              );
            }
            return new Response(
              JSON.stringify({ path: reqPath, content: content, archived: true }),
              { status: 200, headers: { 'Content-Type': 'application/json' } }
            );
          });
        });
      }

      // Memoize static /api/state so Argon's background poll doesn't re-fetch 4 MB JSON
      if (u.origin === window.location.origin && u.pathname === '/api/state') {
        if (!stateCache) {
          stateCache = origFetch('/api/state', init).then(function (r) {
            return r.text();
          });
        }
        return stateCache.then(function (txt) {
          return new Response(txt, {
            status: 200,
            headers: { 'Content-Type': 'application/json' }
          });
        });
      }

      if (u.origin === window.location.origin && u.pathname === '/api/events') {
        return origFetch('/api/events', init);
      }
    } catch (_) {}

    return origFetch(input, init);
  };
})();
