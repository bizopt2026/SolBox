import pytest

from app.config import load_settings


def test_load_settings_resolves_data_dir_relative_to_config(tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_text('data_dir = "data"\nsecret_key = "k"\n', encoding="utf-8")
    s = load_settings(cfg)
    assert s.data_dir == tmp_path / "data"
    assert s.db_path == tmp_path / "data" / "app.db"
    assert s.knowledge_dir == tmp_path / "data" / "knowledge"
    assert s.ai_concurrency == 1 and s.ai_timeout_s == 600


@pytest.mark.parametrize("key", ['""', '"change-me"', '"  "'])
def test_weak_secret_key_exits(tmp_path, key):
    cfg = tmp_path / "config.toml"
    cfg.write_text(f'data_dir = "data"\nsecret_key = {key}\n', encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        load_settings(cfg)
    assert "secret_key" in str(e.value) and "token_urlsafe" in str(e.value)


def test_utf8_bom_config_loads(tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_bytes(b'\xef\xbb\xbfdata_dir = "data"\nsecret_key = "k"\n')
    assert load_settings(cfg).data_dir == tmp_path / "data"


def test_backslash_windows_path_exits_with_hint(tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_text('data_dir = "C:\\solbox\\data"\nsecret_key = "k"\n', encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        load_settings(cfg)
    assert "작은따옴표" in str(e.value) and "/" in str(e.value)


def test_retired_mcp_switch_owner_is_ignored(tmp_path):
    """2026-12-16 MCP 서버를 없앴다. 회사 PC 의 config.toml 에 mcp_switch_owner 가 남아 있어도 서버가 뜬다."""
    cfg = tmp_path / "config.toml"
    cfg.write_text('data_dir = "data"\nsecret_key = "k"\nmcp_switch_owner = "admin"\n', encoding="utf-8")
    s = load_settings(cfg)
    assert s.data_dir == tmp_path / "data" and not hasattr(s, "mcp_switch_owner")
    cfg.write_text('data_dir = "data"\nsecret_key = "k"\nmcp_owner = "admin"\n', encoding="utf-8")
    with pytest.raises(SystemExit, match="알 수 없는 설정 키: mcp_owner"):
        load_settings(cfg)


def test_research_internal_domains(tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_text('data_dir = "data"\nsecret_key = "k"\n', encoding="utf-8")
    assert load_settings(cfg).research_internal_domains == []
    cfg.write_text('data_dir = "data"\nsecret_key = "k"\nresearch_internal_domains = [" .Intra.Example.co.kr "]\n', encoding="utf-8")
    assert load_settings(cfg).research_internal_domains == ["intra.example.co.kr"]
    for bad in ('"intra.example.co.kr"', '[""]', '["a b"]', "[1]"):
        cfg.write_text(f'data_dir = "data"\nsecret_key = "k"\nresearch_internal_domains = {bad}\n', encoding="utf-8")
        with pytest.raises(SystemExit, match="research_internal_domains"):
            load_settings(cfg)
