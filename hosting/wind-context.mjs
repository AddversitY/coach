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
  return /\b(passing|pass yards|pass attempts|kicker|kicking|field goals?|game total|totals?)\b/i.test(String(question || ''));
}

export function forecastNote(observations, question, eventId) {
  if (!asksForecastContext(question) || !eventId) return null;
  const rows = (observations || []).filter(row => row && row.kind === 'weather' && row.value && (!eventId || row.eventId === eventId));
  const text = rows.map(row => row.value.context).find(value => typeof value === 'string' && value.includes('The chance is not changed'));
  return text || null;
}
