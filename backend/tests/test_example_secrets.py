import re
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SECRET_NAME = re.compile(
    r"^(?:DEMO_SESSION_SECRET|ASSET_SIGNING_SECRET|[A-Z0-9_-]*API[_-]?KEY)$",
    re.IGNORECASE,
)
ASSIGNMENT = re.compile(r"^\s*([A-Z][A-Z0-9_-]*)\s*[:=]\s*(.*?)\s*$")
PLACEHOLDER = re.compile(
    r"(?:replace|placeholder|example|changeme|your[_-]|dummy|fake|<|>|\$\{)",
    re.IGNORECASE,
)


def test_tracked_examples_do_not_contain_real_secrets() -> None:
    tracked_examples = subprocess.check_output(
        ["git", "ls-files", "--", "*.example"],
        cwd=ROOT,
        text=True,
    ).splitlines()
    unsafe_values = []

    for relative_path in tracked_examples:
        path = ROOT / relative_path
        for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            match = ASSIGNMENT.match(line)
            if not match or not SECRET_NAME.match(match.group(1)):
                continue

            value = match.group(2).split("#", 1)[0].strip().strip("\"'")
            if len(value) >= 20 and not PLACEHOLDER.search(value):
                unsafe_values.append(f"{relative_path}:{line_number}:{match.group(1)}")

    assert not unsafe_values, "Real-looking secret values in tracked examples: " + ", ".join(
        unsafe_values
    )
