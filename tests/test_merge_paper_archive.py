import io
import tarfile
import zipfile

import pytest

from astroagent.errors import ServiceError
from astroagent.paper_archive import extract_latex_archive

TEX = b"\\documentclass{article}\n\\begin{document}Hello\\end{document}\n"


def _tar(name, content, *, link=False):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as archive:
        member = tarfile.TarInfo(name)
        if link:
            member.type = tarfile.SYMTYPE
            member.linkname = "main.tex"
        else:
            member.size = len(content)
        archive.addfile(member, io.BytesIO(content))
    return stream.getvalue()


@pytest.mark.parametrize("fmt", ["zip", "tar", "7z"])
def test_template_import_formats(fmt):
    buffer = io.BytesIO()
    if fmt == "tar":
        raw = _tar("template/main.tex", TEX)
    elif fmt == "zip":
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("template/main.tex", TEX)
        raw = buffer.getvalue()
    else:
        py7zr = pytest.importorskip("py7zr")
        with py7zr.SevenZipFile(buffer, "w") as archive:
            archive.writestr(TEX, "template/main.tex")
        raw = buffer.getvalue()
    files, _, _ = extract_latex_archive(raw, f"template.{fmt}")
    assert [file.path for file in files] == ["main.tex"]
    assert files[0].text_content == TEX.decode()


def test_tar_links_rejected():
    with pytest.raises(ServiceError) as error:
        extract_latex_archive(_tar("link.tex", b"", link=True), "template.tar.gz")
    assert error.value.status_code == 422


def test_invalid_zip_returns_service_error():
    with pytest.raises(ServiceError) as error:
        extract_latex_archive(b"PK\x03\x04broken", "template.zip")
    assert error.value.status_code == 422


def test_7z_nested_files_are_extracted_to_memory_only():
    py7zr = pytest.importorskip("py7zr")
    buffer = io.BytesIO()
    with py7zr.SevenZipFile(buffer, "w") as archive:
        archive.writestr(TEX, "template/main.tex")
        archive.writestr(b"@article{sample,title={Synthetic}}", "template/refs.bib")
        archive.writestr(b"ignored", "template/.DS_Store")
    files, _, _ = extract_latex_archive(buffer.getvalue(), "template.7z")
    assert {file.path for file in files} == {"main.tex", "refs.bib"}
    assert next(file for file in files if file.path == "main.tex").text_content == TEX.decode()


def test_7z_declared_bounds_are_checked_before_extract(monkeypatch):
    py7zr = pytest.importorskip("py7zr")
    from astroagent import paper_archive

    buffer = io.BytesIO()
    with py7zr.SevenZipFile(buffer, "w") as archive:
        archive.writestr(TEX, "main.tex")
        archive.writestr(b"synthetic note text", "note.txt")
    monkeypatch.setattr(paper_archive, "MAX_UNCOMPRESSED_TOTAL_BYTES", len(TEX) + 1)
    with pytest.raises(ServiceError) as error:
        extract_latex_archive(buffer.getvalue(), "template.7z")
    assert error.value.status_code == 413


def test_7z_links_are_rejected(tmp_path):
    py7zr = pytest.importorskip("py7zr")
    target = tmp_path / "main.tex"
    target.write_bytes(TEX)
    link = tmp_path / "linked.tex"
    link.symlink_to(target.name)
    buffer = io.BytesIO()
    with py7zr.SevenZipFile(buffer, "w", dereference=False) as archive:
        archive.write(link, "linked.tex")
    with pytest.raises(ServiceError) as error:
        extract_latex_archive(buffer.getvalue(), "template.7z")
    assert error.value.status_code == 422
