"""lucid_link.py: the link-parsing and inode-walk half of resolve-lucid.sh (LucidLink 3, 2026-11-27).
Run: python3 -m pytest scripts/tests"""
import base64
import importlib.util
import os
import sys
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location("lucid_link", Path(__file__).resolve().parents[1] / "lucid_link.py")
ll = importlib.util.module_from_spec(_spec)
sys.modules["lucid_link"] = ll  # dataclasses look the module up while it loads
_spec.loader.exec_module(ll)

WS = "fd7151b1-9200-4225-b0c8-7a839cae8d5b"
MVO = "409c1cc0-d6a9-40ea-8070-8bf4ef2d6012"


def new_link(parent, entry, fs_id=MVO, kind="l"):
    ids = base64.urlsafe_b64encode(f"{WS}/{fs_id}/{parent}/{entry}".encode()).decode().rstrip("=")
    return f"https://app.lucidlink.com/{kind}/1/{ids}/AbC-123_xyz"


# -- parsing ------------------------------------------------------------------


def test_object_id_is_the_inode_on_the_lucidlink3_mount():
    # Shinkai 01_FINISHING_FILES, read off the mini's LL3 mount.
    assert ll.object_inode("28:38258") == 120259122546
    assert ll.object_inode("6:12591") == (6 << 32) | 12591
    assert ll.object_inode("nope") is None


def test_new_link_parses_to_mount_inode_and_the_lucidlink_open_url():
    url = new_link("26:261", "26:262")
    link = ll.parse(url, mount_base="/Volumes/crunchyroll")
    assert link.kind == "ll3"
    assert link.mount == "/Volumes/crunchyroll/mvo"
    assert link.inode == (26 << 32) | 262
    assert link.open_url == "lucidlink://direct-link?linkPath=" + url.removeprefix("https://app.lucidlink.com")


def test_guest_links_parse_too():
    link = ll.parse(new_link("1:2", "1:3", kind="g"), mount_base="/V")
    assert link.kind == "ll3" and link.open_url.startswith("lucidlink://direct-link?linkPath=/g/1/")


def test_new_link_on_an_unknown_filespace_is_an_error():
    with pytest.raises(ll.LinkError, match="filespace"):
        ll.parse(new_link("1:2", "1:3", fs_id="00000000-0000-0000-0000-000000000000"), mount_base="/V")


def test_garbled_new_link_is_an_error():
    with pytest.raises(ll.LinkError):
        ll.parse("https://app.lucidlink.com/l/1/bm90LWEtbGluaw/tok", mount_base="/V")


def test_old_link_parses_to_mount_inode_and_name_with_no_open_url():
    link = ll.parse("lucid://mvo.crunchyroll/file/28:38258/01_FINISHING_FILES", mount_base="/Volumes/crunchyroll")
    assert link.kind == "ll2"
    assert link.mount == "/Volumes/crunchyroll/mvo"
    assert link.inode == 120259122546
    assert link.name == "01_FINISHING_FILES"
    assert link.open_url == ""


def test_old_link_name_is_url_decoded_and_query_dropped():
    link = ll.parse("lucid://creativemarketing.crunchyroll/file/94:107132/Promo%5Fv1%2Eprproj?reveal=true", mount_base="/V")
    assert link.mount == "/V/creativemarketing"
    assert link.name == "Promo_v1.prproj"


def test_retired_marketing_filespace_is_an_error():
    with pytest.raises(ll.LinkError, match="retired"):
        ll.parse("lucid://marketing.crunchyroll/file/1:2/X", mount_base="/V")


def test_not_a_lucid_link_is_an_error():
    with pytest.raises(ll.LinkError):
        ll.parse("https://example.com/x", mount_base="/V")


# -- inode walk ---------------------------------------------------------------


def _tree(tmp_path):
    target = tmp_path / "mvo/01_MVO/Show/Arc/SPOT_001/01_FINISHING_FILES"
    target.mkdir(parents=True)
    (tmp_path / "mvo/01_MVO/Other/x").mkdir(parents=True)
    (target / "clip.mov").write_text("x")
    return target


def test_walk_finds_a_folder_by_inode(tmp_path):
    target = _tree(tmp_path)
    assert ll.walk(target.stat().st_ino, [tmp_path / "mvo"], budget_s=10) == target


def test_walk_finds_a_file_by_inode(tmp_path):
    f = _tree(tmp_path) / "clip.mov"
    assert ll.walk(f.stat().st_ino, [tmp_path / "mvo"], budget_s=10) == f


def test_walk_tries_roots_in_order_and_returns_none_on_a_miss(tmp_path):
    target = _tree(tmp_path)
    assert ll.walk(target.stat().st_ino, [tmp_path / "missing", target.parent], budget_s=10) == target
    assert ll.walk(1, [tmp_path / "mvo"], budget_s=10) is None


def test_walk_respects_max_depth(tmp_path):
    target = _tree(tmp_path)
    assert ll.walk(target.stat().st_ino, [tmp_path / "mvo"], budget_s=10, max_depth=3) is None


def test_walk_stops_at_the_budget(tmp_path):
    target = _tree(tmp_path)
    assert ll.walk(target.stat().st_ino, [tmp_path / "mvo"], budget_s=0) is None


def test_walk_does_not_follow_symlinked_dirs(tmp_path):
    target = _tree(tmp_path)
    os.symlink(target.parent, tmp_path / "mvo/loop")
    assert ll.walk(target.stat().st_ino, [tmp_path / "mvo"], budget_s=10) == target


# -- CLI ----------------------------------------------------------------------


def test_cli_parse_prints_tab_separated_fields(capsys):
    assert ll.main(["parse", "lucid://mvo.crunchyroll/file/28:38258/FIN", "--mount-base", "/V"]) == 0
    assert capsys.readouterr().out == "ll2\t/V/mvo\t120259122546\t-\tFIN\n"


def test_cli_parse_error_exits_2(capsys):
    assert ll.main(["parse", "https://example.com/x"]) == 2
    assert "error:" in capsys.readouterr().err


def test_cli_walk_prints_the_path_or_exits_1(tmp_path, capsys):
    target = _tree(tmp_path)
    assert ll.main(["walk", str(target.stat().st_ino), str(tmp_path / "mvo")]) == 0
    assert capsys.readouterr().out == f"{target}\n"
    assert ll.main(["walk", "1", str(tmp_path / "mvo")]) == 1
