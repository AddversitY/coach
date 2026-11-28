/** Wind as context for passing and kicking. The chance is not adjusted. */

export function windContext(wind, roof) {
  if (roof === 'dome' || roof === 'closed') return null;
  let mph = null;
  if (typeof wind === 'number' && Number.isFinite(wind)) mph = wind;
  else {
    const match = String(wind ?? '').match(/(\d+(?:\.\d+)?)/);
    if (match) mph = Number(match[1]);
  }
  if (mph == null || mph < 15) return null;
  const shown = Number.isInteger(mph) ? String(mph) : String(Math.round(mph * 10) / 10);
  return `Wind context: ${shown} mph at kickoff. Passing and kicking are being read in that wind. This is a comparison, not a pick. The chance on the card is not changed for the wind. Kicker prop prices are unavailable unless a book posts field goals or kicking points.`;
}
