"""The spelling a path has on the disk (utils/disk_spelling), on the real disk: where two
spellings are one file they give one path; where they are two files each keeps its own."""
import os
import unicodedata

from utils.disk_spelling import folds_case, on_disk, same_name


def test_one_file_has_one_path_whatever_it_is_called(tmp_path):
    root = tmp_path.resolve()
    (root / "Services/Swarm-Jobs").mkdir(parents=True)
    (root / "Services/Swarm-Jobs/User.yaml").write_text("x")
    other = root / "services/swarm-jobs/USER.yaml"
    if other.exists():
        assert folds_case(root) and on_disk(other) == root / "Services/Swarm-Jobs/User.yaml"
        assert same_name("User-Jobs.yaml", "user-jobs.yaml", root / "Services")
    else:
        assert not folds_case(root) and on_disk(other) == other
        assert not same_name("User-Jobs.yaml", "user-jobs.yaml", root / "Services")
    assert on_disk(root / "Services/new/File.txt") == root / "Services/new/File.txt"      # not there: as written
    assert same_name("a", "a", root) and not same_name("a", "b", root)


def test_a_name_sent_in_the_other_unicode_form(tmp_path):
    root = tmp_path.resolve()
    (root / "R\u00e9sum\u00e9").mkdir()
    sent = root / unicodedata.normalize("NFD", "R\u00e9sum\u00e9")
    if sent.exists():
        assert on_disk(sent).name in os.listdir(root)


def test_a_link_is_followed_first(tmp_path):
    root = tmp_path.resolve()
    (root / "Real").mkdir()
    (root / "Link").symlink_to(root / "Real")
    assert on_disk(root / "Link/x") == root / "Real/x"
