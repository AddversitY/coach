/** Pre-kickoff forecast as context. The chance is not adjusted. */

function show(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return null;
  return Number.isInteger(number) ? String(number) : String(Math.round(number * 10) / 10);
}

function windMph(wind) {
  if (typeof wind === 'number' && Number.isFinite(wind)) return wind;
  const match = String(wind ?? '').match(/(\d+(?:\.\d+)?)/);
  return match ? Number(match[1]) : null;
}

export function forecastContext({wind, temp, rain, roof} = {}) {
  if (roof === 'dome' || roof === 'closed') return null;
  const mph = windMph(wind);
  const degrees = typeof temp === 'number' && Number.isFinite(temp) ? temp : null;
  const mm = typeof rain === 'number' && Number.isFinite(rain) ? rain : null;
  if (mph == null && degrees == null && mm == null) return null;
  const parts = [
    mph == null ? 'wind unavailable' : `${show(mph)} mph wind`,
    degrees == null ? 'temperature unavailable' : `${show(degrees)} F`,
    mm == null ? 'rain unavailable' : `${show(mm)} mm rain`,
  ];
  return `Forecast context: ${parts.join(', ')} at kickoff. Passing, kicking, and the game total are being read against that forecast. This is a comparison, not a pick. The chance is not changed.`;
}

export function windContext(wind, roof, temp, rain) {
  return forecastContext({wind, temp, rain, roof});
}

export function asksForecastContext(question) {
  return /\b(passing|pass yards|pass attempts|kicker|kicking|field goals?|game total|totals?|wind|weather|rain|temperature)\b/i.test(String(question || ''));
}

function storedForecast(value) {
  if (!value || typeof value !== 'object') return null;
  if (typeof value.context === 'string' && value.context.includes('The chance is not changed')) return value.context;
  const wind = value.wind ?? value.windMph ?? value.windSpeed;
  const temp = typeof value.temp === 'number' ? value.temp : (typeof value.temperature === 'number' ? value.temperature : null);
  const rain = ['rain', 'rainMm', 'precipitation'].map(key => value[key]).find(item => typeof item === 'number' && Number.isFinite(item));
  return forecastContext({wind, temp, rain, roof: value.roof});
}

function mentions(question, name) {
  const text = String(name || '').trim();
  if (text.length < 3) return false;
  const q = ` ${String(question || '').toLowerCase().replace(/[^a-z0-9 ]/g, ' ').replace(/\s+/g, ' ')} `;
  const full = ` ${text.toLowerCase()} `;
  if (q.includes(full)) return true;
  const nick = text.split(/\s+/).at(-1);
  return Boolean(nick && nick.length >= 3 && q.includes(` ${nick.toLowerCase()} `));
}

/** The one game both teams in the question name. Two matches stay unresolved. */
export function eventIdFromQuestion(question, events) {
  const hits = [];
  const seen = new Set();
  for (const event of events || []) {
    if (!event?.id || seen.has(event.id)) continue;
    const away = mentions(question, event.away) || mentions(question, event.awayCode);
    const home = mentions(question, event.home) || mentions(question, event.homeCode);
    if (away && home) {
      seen.add(event.id);
      hits.push(event.id);
    }
  }
  return hits.length === 1 ? hits[0] : null;
}

export function forecastNote(observations, question, eventId, events) {
  if (!asksForecastContext(question)) return null;
  const id = eventId || eventIdFromQuestion(question, events);
  if (!id) return null;
  const rows = (observations || [])
    .filter(row => row && row.kind === 'weather' && row.value && row.eventId === id)
    .sort((a, b) => Date.parse(b.observedAt || 0) - Date.parse(a.observedAt || 0));
  for (const row of rows) {
    const text = storedForecast(row.value);
    if (text) return text;
  }
  return null;
}
