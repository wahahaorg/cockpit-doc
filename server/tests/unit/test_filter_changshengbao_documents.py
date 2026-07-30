import importlib.util
from pathlib import Path


SCRIPT_PATH = Path(__file__).parents[3] / "scripts" / "filter_changshengbao_documents.py"
SPEC = importlib.util.spec_from_file_location("filter_changshengbao_documents", SCRIPT_PATH)
module = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(module)


def test_parse_ocr_payload_supports_text_and_lines():
    assert module.parse_ocr_payload({"text": "包含长生保"}) == "包含长生保"
    assert module.parse_ocr_payload({"lines": [{"text": "长生"}, {"text": "保"}]}) == "长生\n保"


def test_run_flattens_matches_without_changing_sources(tmp_path, monkeypatch):
    first = tmp_path / "甲" / "保单.jpg"
    second = tmp_path / "乙" / "保单.jpg"
    ignored = tmp_path / "乙" / "其他.jpg"
    for path, content in [
        (first, b"match-one"),
        (second, b"match-two"),
        (ignored, b"ignore"),
    ]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    monkeypatch.setattr(
        module,
        "document_contains_keyword",
        lambda path, _ocr: path.name == "保单.jpg",
    )
    output = tmp_path / "长生保筛选结果"

    exit_code = module.run(tmp_path, output, lambda _path: "")

    assert exit_code == 0
    assert first.read_bytes() == b"match-one"
    assert second.read_bytes() == b"match-two"
    assert ignored.exists()
    copied_contents = {
        (output / "保单.jpg").read_bytes(),
        (output / "保单__2.jpg").read_bytes(),
    }
    assert copied_contents == {b"match-one", b"match-two"}


def test_output_directory_is_not_scanned_again(tmp_path):
    source = tmp_path / "输入" / "文档.png"
    copied = tmp_path / "结果" / "旧结果.png"
    source.parent.mkdir()
    copied.parent.mkdir()
    source.write_bytes(b"source")
    copied.write_bytes(b"copied")

    documents = module.iter_documents(tmp_path, tmp_path / "结果")

    assert documents == [source]
