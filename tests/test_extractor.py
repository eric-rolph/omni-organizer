import base64
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PIL import Image

from extractor import Extractor


def test_extract_plain_text_respects_max_lines(tmp_path):
    sample = tmp_path / "notes.txt"
    sample.write_text("\n".join(f"line {i}" for i in range(10)), encoding="utf-8")

    extractor = Extractor(max_text_lines=3)
    result = extractor.digest(sample)

    assert result["type"] == "text"
    assert result["content"].splitlines() == ["line 0", "line 1", "line 2"]


def test_extract_binary_unknown_file_returns_none_digest(tmp_path):
    binary = tmp_path / "blob.bin"
    binary.write_bytes(b"\xff\xfe\x00\x80\x81")

    extractor = Extractor()
    assert extractor.digest(binary) == {"type": "none", "content": None}


def test_extract_pdf_uses_first_page_and_truncates(tmp_path):
    pdf = tmp_path / "report.pdf"
    pdf.write_bytes(b"%PDF-1.4")

    fake_page = MagicMock()
    fake_page.extract_text.return_value = "A" * 2500
    fake_reader = SimpleNamespace(pages=[fake_page])

    with patch("extractor.PdfReader", return_value=fake_reader):
        result = Extractor().digest(pdf)

    assert result["type"] == "text"
    assert len(result["content"]) == 2000


def test_extract_pdf_handles_empty_or_none_text(tmp_path):
    pdf = tmp_path / "empty.pdf"
    pdf.write_bytes(b"%PDF-1.4")

    fake_page = MagicMock()
    fake_page.extract_text.return_value = None
    with patch("extractor.PdfReader", return_value=SimpleNamespace(pages=[fake_page])):
        assert Extractor().digest(pdf) == {"type": "text", "content": ""}

    with patch("extractor.PdfReader", return_value=SimpleNamespace(pages=[])):
        assert Extractor().digest(pdf) == {"type": "text", "content": ""}


def test_extract_docx_joins_paragraphs(tmp_path):
    docx_file = tmp_path / "memo.docx"
    docx_file.write_bytes(b"PK")

    fake_doc = SimpleNamespace(
        paragraphs=[SimpleNamespace(text="First"), SimpleNamespace(text="Second")]
    )
    with patch("extractor.Document", return_value=fake_doc):
        result = Extractor().digest(docx_file)

    assert result == {"type": "text", "content": "First\nSecond"}


def test_extract_audio_metadata_formats_tags(tmp_path):
    audio_file = tmp_path / "song.mp3"
    audio_file.write_bytes(b"ID3")

    fake_audio = SimpleNamespace(tags={"artist": ["Band"], "title": ["Track"]})
    with patch("extractor.MutagenFile", return_value=fake_audio):
        result = Extractor().digest(audio_file)

    assert result["type"] == "text"
    assert "artist: ['Band']" in result["content"]
    assert "title: ['Track']" in result["content"]


def test_extract_audio_returns_empty_when_unreadable(tmp_path):
    audio_file = tmp_path / "broken.mp3"
    audio_file.write_bytes(b"bad")

    with patch("extractor.MutagenFile", return_value=None):
        assert Extractor().digest(audio_file) == {"type": "text", "content": ""}


def test_extract_image_converts_rgba_and_resizes_to_jpeg_base64(tmp_path):
    img_path = tmp_path / "pic.png"
    Image.new("RGBA", (800, 400), color=(255, 0, 0, 128)).save(img_path, format="PNG")

    extractor = Extractor(image_max_size=(128, 128))
    result = extractor.digest(img_path)

    assert result["type"] == "image"
    decoded = Image.open(BytesIO(base64.b64decode(result["content"])))
    assert decoded.format == "JPEG"
    assert max(decoded.size) <= 128


def test_extract_corrupt_image_falls_back_gracefully(tmp_path):
    bad_img = tmp_path / "corrupt.png"
    bad_img.write_bytes(b"\xff\x00\xfe\x80")

    result = Extractor().digest(bad_img)
    assert result == {"type": "none", "content": None}


def test_digest_does_not_route_legacy_doc_to_python_docx(tmp_path):
    legacy_doc = tmp_path / "legacy.doc"
    legacy_doc.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1\x00\x00")

    with patch("extractor.Document") as mock_document:
        result = Extractor().digest(legacy_doc)

    mock_document.assert_not_called()
    assert result == {"type": "none", "content": None}


def test_extract_plain_text_caps_oversized_minified_files(tmp_path):
    minified = tmp_path / "bundle.min.js"
    minified.write_text("x" * 20000, encoding="utf-8")

    result = Extractor().digest(minified)
    assert result["type"] == "text"
    assert len(result["content"]) == 8000

    multiline = tmp_path / "big.log"
    multiline.write_text(("A" * 500 + "\n") * 30, encoding="utf-8")
    custom = Extractor(max_text_lines=50, max_text_chars=1200).digest(multiline)
    assert custom["type"] == "text"
    assert len(custom["content"]) == 1200
