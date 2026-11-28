/// Pre-kickoff forecast as context. The chance is not adjusted.
String? forecastContext({
  Object? wind,
  Object? temp,
  Object? rain,
  String? roof,
}) {
  if (roof == 'dome' || roof == 'closed') return null;
  final mph = _number(wind, fromText: true);
  final degrees = temp is num ? temp.toDouble() : null;
  final mm = rain is num ? rain.toDouble() : null;
  if (mph == null && degrees == null && mm == null) return null;
  String show(double value) =>
      value == value.roundToDouble() ? value.toStringAsFixed(0) : value.toStringAsFixed(1);
  final parts = [
    mph == null ? 'wind unavailable' : '${show(mph)} mph wind',
    degrees == null ? 'temperature unavailable' : '${show(degrees)} F',
    mm == null ? 'rain unavailable' : '${show(mm)} mm rain',
  ];
  return 'Forecast context: ${parts.join(', ')} at kickoff. '
      'Passing, kicking, and the game total are being read against that forecast. '
      'This is a comparison, not a pick. The chance is not changed.';
}

double? _number(Object? value, {bool fromText = false}) {
  if (value is num) return value.toDouble();
  if (!fromText) return null;
  final match = RegExp(r'(\d+(?:\.\d+)?)').firstMatch('${value ?? ''}');
  if (match == null) return null;
  return double.tryParse(match.group(1)!);
}

String? windContext(Object? wind, {String? roof, Object? temp, Object? rain}) {
  return forecastContext(wind: wind, temp: temp, rain: rain, roof: roof);
}

bool asksForecastContext(String question) {
  return RegExp(
    r'\b(passing|pass yards|pass attempts|kicker|kicking|field goals?|game total|totals?)\b',
    caseSensitive: false,
  ).hasMatch(question);
}

String? forecastNote(Iterable<Map>? observations, String question, {String? eventId}) {
  if (!asksForecastContext(question) || observations == null || eventId == null) return null;
  for (final row in observations) {
    if (row['kind'] != 'weather') continue;
    if (row['eventId'] != eventId) continue;
    final value = row['value'];
    final text = value is Map ? value['context'] : null;
    if (text is String && text.contains('The chance is not changed')) return text;
  }
  return null;
}
