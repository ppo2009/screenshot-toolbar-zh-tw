"""踩坑 42：AI 回覆寫到字數上限被截斷，原本照樣當成功；原地潤稿拿它蓋掉整個輸入框，原文後半段就不見了"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import claude_ai  # noqa: E402
import inplace_polish  # noqa: E402


def _post(text, stop):
    return lambda body, key: {"content": [{"type": "text", "text": text}], "stop_reason": stop}


def test_truncated_rewrite_raises():
    with pytest.raises(claude_ai.AIError, match="截斷"):
        claude_ai.rewrite_text("潤稿", "很長的文章", "k", post=_post("只有前半段", "max_tokens"),
                               counter=lambda: 1, modes={"潤稿": "請潤稿"})


def test_complete_rewrite_still_works():
    """自我檢查：正常結束（end_turn）和舊格式沒有 stop_reason 都照常回傳"""
    for stop in ("end_turn", None):
        assert claude_ai.rewrite_text("潤稿", "文章", "k", post=_post("潤好了", stop),
                                      counter=lambda: 1, modes={"潤稿": "請潤稿"}) == "潤好了"


def test_truncated_image_answer_raises():
    with pytest.raises(claude_ai.AIError, match="截斷"):
        claude_ai.describe_image(next(iter(claude_ai.IMAGE_MODES)), b"png", "k",
                                 post=_post("看到一半", "max_tokens"), counter=lambda: 1)


class _Deps:
    """假的系統動作：反白的字複製得到，前景視窗不變"""
    def __init__(self, text):
        self.clip, self.seq_no, self.sent = text, 0, []

    def keys_free(self):
        return self.wait_release()

    def wait_release(self):
        return True

    def send(self, letter):
        self.sent.append(letter)
        if letter == "C":
            self.seq_no += 1

    def seq(self):
        return self.seq_no

    def foreground(self):
        return 1

    def get_text(self):
        return self.clip

    def set_text(self, text):
        self.clip = text
        return True

    def sleep(self, s):
        pass


def test_inplace_polish_does_not_paste_truncated_result():
    deps = _Deps("原文前半段……原文後半段")

    def rewrite(mode, text):
        return claude_ai.rewrite_text(mode, text, "k", post=_post("只有前半段", "max_tokens"),
                                      counter=lambda: 1, modes={"潤稿": "請潤稿"})
    status, message = inplace_polish.run("潤稿", rewrite, deps)
    assert status == "error" and "截斷" in message
    assert "V" not in deps.sent                         # 沒有貼上
    assert deps.clip == "原文前半段……原文後半段"        # 剪貼簿也還是原文
