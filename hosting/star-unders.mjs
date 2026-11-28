/** Logged test: unders on star players. Never a sentence in an answer.
 *
 * The saved quotes are closing prices, so closing-line value is unavailable.
 * A positive result in the log still is not a pick.
 */

export function starUnderText() {
  return null;
}

export function starUnderAdopted(report) {
  if (!report || report.shown || report.adopted) return false;
  const clv = report.clv || {};
  return clv.passes === true && (clv.n || 0) >= 200 && clv.low > 0 && report.adopted === true;
}
