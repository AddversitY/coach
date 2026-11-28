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
    r'\b(passing|pass yards|pass attempts|kicker|kicking|field goals?|game total|totals?|wind|weather|rain|temperature)\b',
    caseSensitive: false,
  ).hasMatch(question);
}

String? _storedForecast(Object? value) {
  if (value is! Map) return null;
  final context = value['context'];
  if (context is String && context.contains('The chance is not changed')) return context;
  final wind = value['wind'] ?? value['windMph'] ?? value['windSpeed'];
  final temp = value['temp'] is num
      ? value['temp']
      : value['temperature'] is num
      ? value['temperature']
      : null;
  final rain = value['rain'] is num
      ? value['rain']
      : value['rainMm'] is num
      ? value['rainMm']
      : value['precipitation'] is num
      ? value['precipitation']
      : null;
  return forecastContext(wind: wind, temp: temp, rain: rain, roof: value['roof']?.toString());
}

bool _mentions(String question, Object? name) {
  final text = '${name ?? ''}'.trim();
  if (text.length < 3) return false;
  final q = ' ${question.toLowerCase().replaceAll(RegExp(r'[^a-z0-9 ]'), ' ').replaceAll(RegExp(r'\s+'), ' ')} ';
  if (q.contains(' ${text.toLowerCase()} ')) return true;
  final nick = text.split(RegExp(r'\s+')).last;
  return nick.length >= 3 && q.contains(' ${nick.toLowerCase()} ');
}

/// The one game both teams in the question name. Two matches stay unresolved.
String? eventIdFromQuestion(String question, Iterable<Map>? events) {
  final hits = <String>[];
  final seen = <String>{};
  for (final event in events ?? const <Map>[]) {
    final id = event['id'];
    if (id is! String || !seen.add(id)) continue;
    final away = _mentions(question, event['away']) || _mentions(question, event['awayCode']);
    final home = _mentions(question, event['home']) || _mentions(question, event['homeCode']);
    if (away && home) hits.add(id);
  }
  return hits.length == 1 ? hits.single : null;
}

String? forecastNote(
  Iterable<Map>? observations,
  String question, {
  String? eventId,
  Iterable<Map>? events,
}) {
  if (!asksForecastContext(question) || observations == null) return null;
  final id = (eventId != null && eventId.isNotEmpty) ? eventId : eventIdFromQuestion(question, events);
  if (id == null) return null;
  final rows = observations.where((row) => row['kind'] == 'weather' && row['eventId'] == id && row['value'] != null).toList()
    ..sort((a, b) => '${b['observedAt'] ?? ''}'.compareTo('${a['observedAt'] ?? ''}'));
  for (final row in rows) {
    final text = _storedForecast(row['value']);
    if (text != null) return text;
  }
  return null;
}
