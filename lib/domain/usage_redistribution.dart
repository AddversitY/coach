/// Past shares when a top player is out. Context only. Never a new chance.
String? usageContextText(Map? report, String question) {
  if (report == null || report['affectsServedNumber'] == true) return null;
  if (!RegExp(r'\b(out|injured|injury|scratch|inactive|backup)\b', caseSensitive: false).hasMatch(question)) {
    return null;
  }
  final text = report['context'];
  if (text is! String || !text.contains('does not change the chance')) return null;
  return text;
}
