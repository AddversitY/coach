/// Wind as context for passing and kicking. The chance is not adjusted.
String? windContext(Object? wind, {String? roof}) {
  if (roof == 'dome' || roof == 'closed') return null;
  double? mph;
  if (wind is num) {
    mph = wind.toDouble();
  } else {
    final match = RegExp(r'(\d+(?:\.\d+)?)').firstMatch('${wind ?? ''}');
    if (match != null) mph = double.tryParse(match.group(1)!);
  }
  if (mph == null || mph < 15) return null;
  final shown = mph == mph.roundToDouble() ? mph.toStringAsFixed(0) : mph.toStringAsFixed(1);
  return 'Wind context: $shown mph at kickoff. Passing and kicking are being read in that wind. '
      'This is a comparison, not a pick. The chance on the card is not changed for the wind. '
      'Kicker prop prices are unavailable unless a book posts field goals or kicking points.';
}
