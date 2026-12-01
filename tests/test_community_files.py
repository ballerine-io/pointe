"""The forms a contributor fills in: each issue form parses and routes, and the pull request template asks for what
CONTRIBUTING.md and CI require."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
FORMS = ROOT / ".github" / "ISSUE_TEMPLATE"


def test_every_issue_form_parses_and_has_a_required_field():
    names = set()
    for path in sorted(FORMS.glob("*.yml")):
        if path.name == "config.yml":
            continue
        form = yaml.safe_load(path.read_text())
        assert form["name"] and form["description"], path.name
        assert any(f.get("validations", {}).get("required") for f in form["body"] if f["type"] != "markdown"), path.name
        assert "—" not in path.read_text(), path.name
        names.add(path.stem)
    assert {"bug_report", "feature_request", "harness_request", "platform_request"} <= names


def test_the_bug_form_names_the_installed_command_and_every_client():
    text = (FORMS / "bug_report.yml").read_text()
    assert "pointe doctor" in text and "bin/pointe doctor" not in text
    clients = next(f for f in yaml.safe_load(text)["body"] if f.get("id") == "client")["attributes"]["options"]
    assert any("Mac app" in c for c in clients), clients


def test_the_pull_request_template_asks_for_sign_off_and_the_inner_loop():
    text = (ROOT / ".github" / "pull_request_template.md").read_text()
    assert "git commit -s" in text and "tools/test-changed" in text


def test_contributing_explains_good_first_issues():
    text = (ROOT / "CONTRIBUTING.md").read_text()
    section = text.split("## Good first issues\n", 1)[1].split("\n## ", 1)[0]
    assert "label%3A%22good+first+issue%22" in section and "done when" in section.lower()
