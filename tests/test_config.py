from recruiter.config import load_prompt


def test_highest_prompt_version_wins(tmp_path):
    (tmp_path / "evaluate.v1.md").write_text("alt", encoding="utf-8")
    (tmp_path / "evaluate.v12.md").write_text("neu", encoding="utf-8")
    (tmp_path / "evaluate.v2.md").write_text("mittel", encoding="utf-8")
    prompt = load_prompt("evaluate", tmp_path)
    assert prompt.version == "evaluate.v12" and prompt.text == "neu"


def test_all_prompts_present():
    for name in ("extract_profile", "build_rubric", "evaluate", "questions"):
        assert load_prompt(name).version.startswith(name)
