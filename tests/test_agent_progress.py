import pytest

from astroagent.agent_progress import CLOSE, OPEN, PublicProgress, split_public_progress


@pytest.mark.parametrize("size", [1, 2, 7, 22, 80])
def test_split_tag_streaming_and_answer(size):
    notes, answers = [], []
    p = PublicProgress(notes.append, answers.append)
    text = f"  {OPEN}核查实际检索结果。{CLOSE}最终结果"
    for i in range(0, len(text), size):
        p.feed(text[i : i + size])
    p.finish()
    assert notes == ["核查实际检索结果。"]
    assert "".join(answers) == "最终结果"


@pytest.mark.parametrize("text", ["普通回答", " <div>HTML</div>", " ", "<", "hello"])
def test_plain_answer_is_unchanged(text):
    assert split_public_progress(text) == ("", text)


def test_incomplete_and_oversized_blocks_do_not_enter_answer():
    assert split_public_progress(OPEN + "尚未结束") == ("", "")
    assert split_public_progress(OPEN + "x" * 5000 + CLOSE + "answer") == ("", "answer")
