// Zero-KV static API shim for PhysProof v2 (/atlas and /argon).
// Intercepts /api/file?path=... and resolves Lean 4 sources directly from
// pre-sharded static CDN chunks (/data/lean-path-shards.json + chunk-XX.json),
// and caches archived /api/state polls so static exhibition mode stays instant.
// Only successful responses are cached: a failed fetch is reported with its real
// status (or 503) and retried on the next request.
(function () {
  var origFetch = window.fetch.bind(window);
  var shardMapPromise = null;
  var chunkCache = new Map();
  var stateCache = null;

  function jsonResponse(obj, status) {
    return new Response(JSON.stringify(obj), {
      status: status,
      headers: { 'Content-Type': 'application/json' }
    });
  }

  function fetchJson(url) {
    return origFetch(url).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status + ' for ' + url);
      return r.json();
    });
  }

  function getShardMap() {
    if (!shardMapPromise) {
      var p = fetchJson('/data/lean-path-shards.json');
      shardMapPromise = p;
      p.catch(function () { if (shardMapPromise === p) shardMapPromise = null; });
    }
    return shardMapPromise;
  }

  function getChunk(sid) {
    if (!chunkCache.has(sid)) {
      var p = fetchJson('/data/lean-chunks/chunk-' + sid + '.json');
      chunkCache.set(sid, p);
      p.catch(function () { if (chunkCache.get(sid) === p) chunkCache.delete(sid); });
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
            return jsonResponse({ error: 'File not present in static snapshot', path: reqPath }, 404);
          }
          return getChunk(sid).then(function (chunk) {
            var content = chunk && chunk[reqPath];
            if (typeof content !== 'string') {
              return jsonResponse({ error: 'Chunk entry missing', path: reqPath }, 404);
            }
            return jsonResponse({ path: reqPath, content: content, archived: true }, 200);
          });
        }).catch(function (err) {
          console.error('[static-api-shim] /api/file failed:', err);
          return jsonResponse({ error: 'Static snapshot temporarily unavailable', path: reqPath }, 503);
        });
      }

      // Memoize static /api/state so Argon's background poll doesn't re-fetch 4 MB JSON
      if (u.origin === window.location.origin && u.pathname === '/api/state') {
        if (!stateCache) {
          var sp = origFetch('/api/state', init).then(function (r) {
            if (!r.ok) {
              return r.text().then(function (body) {
                var err = new Error('HTTP ' + r.status + ' for /api/state');
                err.status = r.status;
                err.body = body;
                err.contentType = r.headers.get('Content-Type') || 'text/plain';
                throw err;
              });
            }
            return r.text();
          });
          stateCache = sp;
          sp.catch(function () { if (stateCache === sp) stateCache = null; });
        }
        return stateCache.then(
          function (txt) {
            return new Response(txt, {
              status: 200,
              headers: { 'Content-Type': 'application/json' }
            });
          },
          function (err) {
            console.error('[static-api-shim] /api/state failed:', err);
            if (err && err.status) {
              return new Response(err.body, {
                status: err.status,
                headers: { 'Content-Type': err.contentType }
              });
            }
            throw err;
          }
        );
      }

      if (u.origin === window.location.origin && u.pathname === '/api/events') {
        return origFetch('/api/events', init);
      }
    } catch (_) {}

    return origFetch(input, init);
  };
})();
