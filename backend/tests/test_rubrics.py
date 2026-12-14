import json
import tempfile
import unittest
from pathlib import Path

from app.services.rubrics import (
    RubricConfigurationError,
    criteria_for_objective,
    get_rubric_profile,
    load_rubric_file,
)


class RubricServiceTests(unittest.TestCase):
    def test_versioned_profiles_and_objective_weights_load_from_json(self) -> None:
        meta_ad = get_rubric_profile("meta_ad")
        brand_film = get_rubric_profile("brand_film")

        self.assertEqual(meta_ad.version, 1)
        self.assertEqual(brand_film.version, 1)
        self.assertEqual(sum(item.weight for item in meta_ad.criteria), 100)
        self.assertEqual(
            [item.weight for item in criteria_for_objective(meta_ad, "Awareness")],
            [20, 15, 10, 5, 25, 15, 10],
        )

    def test_invalid_rubric_files_are_rejected(self) -> None:
        valid = get_rubric_profile("meta_ad").model_dump(mode="json")
        cases = []

        duplicate_ids = json.loads(json.dumps(valid))
        duplicate_ids["criteria"][1]["id"] = duplicate_ids["criteria"][0]["id"]
        cases.append(duplicate_ids)

        invalid_total = json.loads(json.dumps(valid))
        invalid_total["criteria"][0]["weight"] += 1
        cases.append(invalid_total)

        missing_field = json.loads(json.dumps(valid))
        del missing_field["criteria"][0]["question"]
        cases.append(missing_field)

        missing_stop_hold_rules = json.loads(json.dumps(valid))
        del missing_stop_hold_rules["stop_hold_rules"]
        cases.append(missing_stop_hold_rules)

        with tempfile.TemporaryDirectory(prefix="articog-rubric-tests-") as directory:
            path = Path(directory) / "meta_ad.v1.json"
            for content in cases:
                path.write_text(json.dumps(content), encoding="utf-8")
                with self.subTest(content=content), self.assertRaises(RubricConfigurationError):
                    load_rubric_file(path)


if __name__ == "__main__":
    unittest.main()
