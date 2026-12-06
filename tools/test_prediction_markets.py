import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import prediction_markets as P


class PredictionMarketsTests(unittest.TestCase):
    def test_only_a_later_close_can_score_a_flag(self):
        at = '2026-11-22T17:50:00Z'
        game = {'away': 'ARI', 'home': 'KC', 'kickoff': '2026-11-22T18:00:00Z', 'market': 'h2h'}
        rows = [
            {**game, 'at': at, 'book': 'pinnacle', 'outcome': outcome, 'decimal': 1.91}
            for outcome in ('Kansas City Chiefs', 'Arizona Cardinals')
        ]
        flag = {**game, 'at': at, 'side': 'home', 'book': 'fanduel', 'kind': 'test', 'decimal': 2.1}
        flags = [
            flag,
            {**flag, 'side': 'away', 'clv': 0.025},
            {**flag, 'book': 'betmgm', 'at': '2026-11-22T17:40:00Z'},
        ]
        now = datetime(2026, 11, 23, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory(dir='.') as folder:
            history = Path(folder) / 'history.json'
            output = Path(folder) / 'log.json'
            history.write_text(json.dumps({'observations': rows}))
            output.write_text(json.dumps({'flags': flags}))
            with patch.object(P, 'live_rows', return_value=[]), patch.object(P, 'live_lines', return_value=[]), \
                    patch.object(P, 'datetime') as clock, patch('builtins.print'):
                clock.now.return_value = now
                self.assertEqual(P.main(['--history', str(history), '--output', str(output)]), 0)
            flags = json.loads(output.read_text())['flags']
        # Same snapshot as the close: not scored, and an old score from that
        # snapshot is removed.
        self.assertIsNone(flags[0].get('clv'))
        self.assertIsNone(flags[1]['clv'])
        self.assertEqual(flags[2]['clv'], 0.05)

    def run_main(self, rows, flags, now):
        with tempfile.TemporaryDirectory(dir='.') as folder:
            history = Path(folder) / 'history.json'
            output = Path(folder) / 'log.json'
            history.write_text(json.dumps({'observations': rows}))
            output.write_text(json.dumps({'flags': flags}))
            with patch.object(P, 'live_rows', return_value=[]), patch.object(P, 'live_lines', return_value=[]), \
                    patch.object(P, 'datetime') as clock, patch('builtins.print'):
                clock.now.return_value = now
                self.assertEqual(P.main(['--history', str(history), '--output', str(output)]), 0)
            return json.loads(output.read_text())['flags']

    def test_a_close_saved_hours_before_kickoff_does_not_score(self):
        game = {'away': 'ARI', 'home': 'KC', 'kickoff': '2026-11-22T18:00:00Z', 'market': 'h2h'}
        rows = [
            {**game, 'at': '2026-11-22T10:00:00Z', 'book': 'pinnacle', 'outcome': outcome, 'decimal': 1.91}
            for outcome in ('Kansas City Chiefs', 'Arizona Cardinals')
        ]
        flag = {**game, 'at': '2026-11-22T09:00:00Z', 'side': 'home', 'book': 'fanduel', 'kind': 'test',
                'decimal': 2.1, 'clv': 0.05}
        flags = self.run_main(rows, [flag], datetime(2026, 11, 23, tzinfo=timezone.utc))
        self.assertIsNone(flags[0]['clv'])

    def test_a_score_stays_when_its_close_left_the_store(self):
        game = {'away': 'ARI', 'home': 'KC', 'kickoff': '2026-11-22T18:00:00Z', 'market': 'h2h'}
        flag = {**game, 'at': '2026-11-22T09:00:00Z', 'side': 'home', 'book': 'fanduel', 'kind': 'test',
                'decimal': 2.1, 'clv': 0.05}
        flags = self.run_main([], [flag], datetime(2026, 11, 23, tzinfo=timezone.utc))
        self.assertEqual(flags[0]['clv'], 0.05)


if __name__ == '__main__':
    unittest.main()
