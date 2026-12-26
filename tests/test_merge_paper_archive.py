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
