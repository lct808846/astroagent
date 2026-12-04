import pytest

from astroagent.errors import ServiceError
from astroagent.paper_ai import insert_latex_into_text, merge_bibtex_entries
from astroagent.paper_latex import latex_commands, mask_latex_comments


def test_bibtex_deduplicates_parenthesized_and_braced_entries():
    existing = '@article(existing, title = "{A {nested} title}")'
    incoming = "@article{existing, title = {Duplicate}}\n@book{new, title = {{New}}}"
    merged, added, skipped = merge_bibtex_entries(existing, incoming)
    assert (added, skipped) == (["new"], ["existing"])
    assert existing in merged
    assert "{{New}}" in merged
    assert "Duplicate" not in merged


def test_bibtex_rejects_unclosed_entry_with_a_closed_field():
    with pytest.raises(ServiceError) as exc:
        merge_bibtex_entries("", "@article{key, title = {An unclosed entry}")
    assert exc.value.status_code == 422


def test_latex_scanner_tracks_nested_arguments_and_skips_examples():
    text = (
        "\\section[Short]{Orbit \\emph{fit}}\n"
        "% \\cite{comment}\n"
        "\\citep[see]{\nreal}\n"
        "\\begin{verbatim}\n\\end{document}\n\\end{verbatim}\n"
        "\\end{document}\n"
    )
    commands = list(latex_commands(mask_latex_comments(text)))
    assert [(cmd.name, cmd.argument) for cmd in commands] == [
        ("section", "Orbit \\emph{fit}"),
        ("emph", "fit"),
        ("citep", "\nreal"),
        ("end", "document"),
    ]
    assert commands[-1].start == text.rfind("\\end{document}")


def test_latex_insert_ignores_commented_end_document():
    source = "% \\end{document}\n正文\n\\end{document}\n"
    expected = "% \\end{document}\n正文\n\n新内容\n\n\\end{document}\n"
    assert insert_latex_into_text(source, "新内容") == expected
