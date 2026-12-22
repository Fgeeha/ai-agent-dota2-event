import json

from carnival_agent import updater


def _release(tmp_path, tag, assets=()):
    path = tmp_path / "latest.json"
    path.write_text(json.dumps({"tag_name": tag, "html_url": "https://example/rel",
                                "assets": [{"name": n, "browser_download_url": f"https://dl/{n}"}
                                           for n in assets]}))
    return path.as_uri()


def test_parse_version():
    assert updater.parse_version("v1.10.0") > updater.parse_version("1.9.3")
    assert updater.parse_version("v1.0.0-rc1") == ()


def test_check(tmp_path):
    url = _release(tmp_path, "v0.2.0", ["CarnivalAgent.exe", "CarnivalAgent-0.2.0-x64.msi"])
    upd = updater.check("0.1.0", url)
    assert upd == updater.Update("0.2.0", "https://example/rel",
                                 "https://dl/CarnivalAgent-0.2.0-x64.msi")
    assert updater.check("0.2.0", url) is None          # same version
    assert updater.check("0.3.0", url) is None          # local build is newer
    assert updater.check("0.1.0", _release(tmp_path, "nightly")) is None
    assert updater.check("0.1.0", (tmp_path / "missing.json").as_uri()) is None


def test_current_version_matches_package():
    assert updater.parse_version(updater.current_version()) >= (0, 1, 0)
