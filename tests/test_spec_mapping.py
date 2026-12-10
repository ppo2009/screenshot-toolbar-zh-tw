"""規格.md 和測試要對得上（保哥：規格即真相，驗收條件寫在規格裡，測試照它寫）"""
import glob
import os
import re

ROOT = os.path.join(os.path.dirname(__file__), '..')
SPEC = open(os.path.join(ROOT, "規格.md"), encoding="utf-8").read()
MENTIONED = set(re.findall(r"test_[A-Za-z0-9_]+", SPEC))
TEST_FILES = {os.path.splitext(os.path.basename(p))[0] for p in glob.glob(os.path.join(ROOT, "tests", "test_*.py"))}
# 這幾個是守門或安裝用的，不對應單一功能
NOT_A_FEATURE = {"test_spec_mapping", "test_no_global_state", "test_install_dependencies"}


def test_every_test_named_in_spec_exists():
    missing = sorted(MENTIONED - TEST_FILES)
    assert missing == [], f"規格.md 寫了但找不到的測試檔：{missing}"


def test_every_test_file_belongs_to_a_spec_section():
    orphans = sorted(TEST_FILES - MENTIONED - NOT_A_FEATURE)
    assert orphans == [], f"這些測試檔沒寫進 規格.md 的「對應測試」：{orphans}"
