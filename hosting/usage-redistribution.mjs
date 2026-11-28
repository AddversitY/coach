/** Past target and carry shares when a top player is out. Context only.
 *
 * The served chance changes only after a week-by-week win on both 2025 and
 * 2026. This helper never supplies a new chance.
 */

export function usageContext(report, question) {
  if (!report || report.affectsServedNumber) return null;
  if (!/\b(out|injured|injury|scratch|inactive|backup)\b/i.test(String(question || ''))) return null;
  const text = report.context;
  if (typeof text !== 'string' || !text.includes('does not change the chance')) return null;
  return text;
}
