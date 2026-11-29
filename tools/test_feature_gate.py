"""The production check. No downloads."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import feature_gate


class FeatureGateCheckTests(unittest.TestCase):
    def test_check_accepts_the_empty_production_list(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "registry.json"
            path.write_text(
                json.dumps(
                    {
                        "features": {
                            "qb_epa_diff": {"status": "rejected", "bettingSignal": {"status": "rejected"}}
                        }
                    }
                ),
                encoding="utf-8",
            )
            with patch("production_features.CLOSE_FEATURES", ()):
                feature_gate.check(path)

    def test_check_rejects_a_promoted_signal_without_the_bet_floor(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "registry.json"
            path.write_text(
                json.dumps(
                    {
                        "features": {
                            "qb_epa_diff": {
                                "status": "rejected",
                                "bettingSignal": {"status": "promoted", "scoredBets": 10, "clvLow": 0.01},
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            with patch("production_features.CLOSE_FEATURES", ()):
                with self.assertRaises(SystemExit):
                    feature_gate.check(path)


if __name__ == "__main__":
    unittest.main()
