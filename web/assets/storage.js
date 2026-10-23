/* Tiny durable outbox: a closed tab does not depend solely on an unload request.
 * Local storage is a fallback; the main profile/history remain in SQLite.
 */
(() => {
  const ROOM = 'cv6_room_state', OUTBOX = 'cv6_playback_outbox';
  const read = (key, fallback) => { try { return JSON.parse(localStorage.getItem(key)) || fallback; } catch { return fallback; } };
  const write = (key, value) => { try { localStorage.setItem(key, JSON.stringify(value)); } catch {} };
  async function send(path, body, keepalive = false) {
    const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body), keepalive });
    if (!r.ok) throw new Error('La sauvegarde locale attend le serveur.');
    return r.json();
  }
  let stateTimer;
  function saveRoom(data, immediate = false) {
    write(ROOM, data); clearTimeout(stateTimer);
    const save = () => send('/api/viewer-state', data, true).catch(() => {});
    if (immediate) save(); else stateTimer = setTimeout(save, 180);
  }
  async function restoreRoom(api) {
    const remote = await api('/api/viewer-state'), local = read(ROOM, null);
    if (local && local.client_at > (remote.state?.client_at || 0)) {
      await send('/api/viewer-state', local);
      return api('/api/viewer-state');
    }
    if (remote.state) write(ROOM, remote.state);
    return remote;
  }
  function compact(item) {
    return { url: item.url, youtube_id: item.youtube_id || '',
      title: String(item.title || '').slice(0, 500), channel: String(item.channel || '').slice(0, 200),
      thumbnail: item.thumbnail || '', duration_seconds: item.duration_seconds || null,
      is_film: !!item.is_film, film_title: item.film_title || '', trailer_url: item.trailer_url || '' };
  }
  function playback(item, p) {
    const body = { item: compact(item), position_seconds: p.position_seconds, duration_seconds: p.duration,
      played_seconds: p.played_seconds, ended: p.ended, client_at: p.client_at, origin: 'cinema', preview: false };
    const key = item.is_film ? item.trailer_url : item.url;
    if (!key) return Promise.resolve();
    const pending = read(OUTBOX, {}); pending[key] = body;
    // Bounded outbox, not a copy of the user's whole browsing history.
    const sorted = Object.entries(pending).sort((a, b) => b[1].client_at - a[1].client_at).slice(0, 60);
    write(OUTBOX, Object.fromEntries(sorted));
    return deliver(key, body);
  }
  async function deliver(key, body) {
    try {
      await send('/api/playback', body, true);
      const pending = read(OUTBOX, {});
      if (pending[key]?.client_at === body.client_at) { delete pending[key]; write(OUTBOX, pending); }
    } catch {} // Retry the same timestamp; server ignores stale checkpoints.
  }
  async function flushOutbox() {
    for (const [key, body] of Object.entries(read(OUTBOX, {}))) await deliver(key, body);
  }
  window.CVLocal = { saveRoom, restoreRoom, playback, flushOutbox };
})();
