// Loaded by the page and the classic service worker before either caches a guide.
globalThis.ButacaGuide = (() => {
  const snapshot = 'butaca-guide-v1';
  const stamp = /^(\d{4})-(\d{2})-(\d{2})T(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d{1,6})?)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/;
  const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  const label = value => typeof value === 'string' && value.trim().length > 0;
  const optionalText = value => value == null || typeof value === 'string';
  const date = value => {
    const parts = typeof value === 'string' && value.match(stamp);
    if (!parts || parts[1] === '0000' || !Number.isFinite(Date.parse(value))) return false;
    const calendar = new Date(parts[0].slice(0, 10) + 'T00:00:00Z');
    return calendar.getUTCMonth() + 1 === Number(parts[2]) && calendar.getUTCDate() === Number(parts[3]);
  };
  const mapOf = (value, check) => value === undefined || (object(value) && Object.values(value).every(check));
  const session = value => object(value) && label(value.cinema) && date(value.at) &&
    ['language', 'room', 'url', 'ticket_url', 'projection_format'].every(key => optionalText(value[key]));
  const film = value => object(value) && label(value.title) &&
    (value.score == null || Number.isFinite(value.score)) &&
    Array.isArray(value.sessions) && value.sessions.every(session);
  const valid = value => object(value) && date(value.as_of) && date(value.before) &&
    (value.start === undefined || date(value.start)) &&
    mapOf(value.cinemas, count => Number.isInteger(count) && count >= 0) &&
    mapOf(value.unavailable, reason => typeof reason === 'string') &&
    Array.isArray(value.films) && value.films.every(film);

  return {snapshot, valid};
})();
