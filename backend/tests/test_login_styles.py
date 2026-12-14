import re
import unittest
from pathlib import Path


STYLESHEET = Path(__file__).resolve().parents[2] / "app" / "globals.css"


def extract_print_block(stylesheet: str) -> str:
    match = re.search(r"@media\s+print\s*\{", stylesheet)
    if match is None:
        raise AssertionError("The stylesheet has no @media print block.")

    opening = match.end() - 1
    depth = 0
    for index in range(opening, len(stylesheet)):
        if stylesheet[index] == "{":
            depth += 1
        elif stylesheet[index] == "}":
            depth -= 1
            if depth == 0:
                return stylesheet[opening : index + 1]
            if depth < 0:
                break
    raise AssertionError("The @media print block is not balanced.")


class LoginStylesTests(unittest.TestCase):
    def test_stylesheet_braces_balance_and_login_rules_are_screen_styles(self) -> None:
        stylesheet = STYLESHEET.read_text(encoding="utf-8")
        depth = 0
        for character in stylesheet:
            if character == "{":
                depth += 1
            elif character == "}":
                depth -= 1
                self.assertGreaterEqual(depth, 0, "CSS closing brace without a matching opening brace.")
        self.assertEqual(depth, 0, "CSS contains an unclosed block.")

        print_block = extract_print_block(stylesheet)
        self.assertNotRegex(
            print_block,
            r"\.(?:login-[a-z-]+|retention-[a-z-]+|btn\.danger)\b",
        )

    def test_all_css_variables_have_definitions(self) -> None:
        stylesheet = STYLESHEET.read_text(encoding="utf-8")
        defined = set(re.findall(r"(--[\w-]+)\s*:", stylesheet))
        referenced = set(re.findall(r"var\((--[\w-]+)", stylesheet))
        missing = referenced - defined - {"--font-sora"}
        self.assertEqual(missing, set())


if __name__ == "__main__":
    unittest.main()
