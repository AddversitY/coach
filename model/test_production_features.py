"""Production loads only a promoted feature. No downloads."""

import math
import unittest
from unittest.mock import patch

from nfl_model_v2 import V2Game, V2Scales, project_margin
from production_features import adjust_probability, assert_served, margin_points


def _game():
    return V2Game(
        season=2026,
        week=1,
        game_id="g",
        regular=True,
        margin=3.0,
        total_points=44.0,
        market_margin=3.0,
        market_total=45.0,
        market_cover=0.5,
        market_over=0.5,
        qb_margin=0.0,
        injury_margin=0.0,
        rest_margin=0.0,
        travel_margin=0.0,
        weather_total=0.0,
        injury_total=0.0,
        qb_total=0.0,
    )


class ProductionFeatureTests(unittest.TestCase):
    def test_a_rejected_feature_does_not_move_the_line(self):
        registry = {"features": {"qb_epa_diff": {"status": "rejected", "beta": 5, "trainMean": 0, "trainSd": 1}}}
        moved = project_margin(_game(), V2Scales(), {"qb_epa_diff": 10}, registry)
        self.assertEqual(moved, 3.0)
        with patch("production_features.SERVED_FEATURES", ("qb_epa_diff",)):
            self.assertEqual(margin_points({"qb_epa_diff": 10}, registry), 0.0)

    def test_a_promoted_feature_uses_its_validated_scale(self):
        registry = {
            "features": {
                "qb_epa_diff": {"status": "promoted", "beta": 2.0, "trainMean": 0.0, "trainSd": 1.0}
            }
        }
        self.assertEqual(margin_points({"qb_epa_diff": 1.0}, registry, served=("qb_epa_diff",)), 2.0)
        self.assertEqual(margin_points({"qb_epa_diff": 1.0}, registry, served=()), 0.0)

    def test_a_closing_chance_weight_does_not_move_the_margin(self):
        registry = {
            "features": {
                "travel_zones": {
                    "status": "promoted",
                    "application": "logit_on_close",
                    "stackedOnServedLine": False,
                    "beta": 2.0,
                    "trainMean": 0.0,
                    "trainSd": 1.0,
                }
            }
        }
        self.assertEqual(margin_points({"travel_zones": 1.0}, registry, served=("travel_zones",)), 0.0)
        self.assertEqual(project_margin(_game(), V2Scales(), {"travel_zones": 1.0}, registry), 3.0)
        adjusted = adjust_probability(0.5, {"travel_zones": 1.0}, registry, served=("travel_zones",))
        self.assertAlmostEqual(adjusted, 1.0 / (1.0 + math.exp(-2.0)), places=6)
        untouched = adjust_probability(0.5, {"qb_epa_diff": 1.0}, registry, served=("travel_zones",))
        self.assertAlmostEqual(untouched, 0.5, places=6)

    def test_the_check_fails_when_production_names_an_unpromoted_feature(self):
        registry = {"features": {"qb_epa_diff": {"status": "candidate"}}}
        with self.assertRaises(SystemExit):
            assert_served(registry, ("qb_epa_diff",))

    def test_the_check_fails_when_a_promoted_feature_is_left_unloaded(self):
        registry = {
            "features": {
                "qb_epa_diff": {
                    "status": "promoted",
                    "beta": 1,
                    "trainMean": 0,
                    "trainSd": 1,
                    "evidence": {
                        "2025": {"markets": {"win": {"beats": True}}},
                        "2026": {"markets": {"win": {"beats": True}}},
                    },
                }
            }
        }
        with self.assertRaises(SystemExit):
            assert_served(registry, (), ())


if __name__ == "__main__":
    unittest.main()
