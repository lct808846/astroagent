"""Direct chat paper operations with explicit action and exact user content."""

import json
import re
from contextvars import ContextVar

from pydantic import ValidationError

from astroagent.errors import ServiceError
from astroagent.literature_io import export_bibtex
from astroagent.paper_latex import bibtex_entries, latex_commands, mask_latex_comments
from astroagent.paper_schemas import PaperHandoffApplyRequest, PaperHandoffCreateRequest

paper_request_runner = ContextVar("paper_request_runner", default=None)


async def apply_paper_command(request, paper_id, payload):
    from astroagent.api.papers import apply_paper_handoff, create_paper_from_research

    if paper_id is None:
        result = await create_paper_from_research(request, payload)
        return {
            "status": "created",
            "title": result.paper.title,
            "url": f"/papers/{result.paper.id}",
        }
    result = await apply_paper_handoff(request, paper_id, payload)
    return {
        "status": "applied",
        "message": result.message,
        "skipped_keys": result.skipped_keys,
        "url": f"/papers/{result.paper_id}",
    }


_REFERENCE = re.compile(
    r"\s*(?:请你?|帮我|我想|我要|请帮我)?\s*(?:把|将)\s*我?的?个人文献库(?:里|中)?的?\s*"
    r"(?:文献)?(?P<item>《[^》\n]+》|[^《》\n]+?)\s*(?:这篇)?(?:文献)?\s*"
    r"(?:加入|添加|写入|插入)(?:至|到)?\s*我?的?(?:协作)?论文\s*"
    r"(?P<title>《[^》\n]+》|[^《》\n]+?)\s*的?参考文献(?:中|里)?"
    r"(?:[，,。]\s*(?:请你?|并)?(?:撰写|生成|编写)\s*latex\s*代码并(?:加入|写入|插入))?"
    r"(?:[，,。]\s*并?在引言第(?P<para>[一二三四五六七八九1-9])段(?:末尾|末)?(?:插入|加入)引用)?[。.!！]?\s*",
    re.I,
)


def _reference_edit(text, key, paragraph, bib_path):
    masked = mask_latex_comments(text)
    commands = list(latex_commands(masked))
    bib = [cmd for cmd in commands if cmd.name in ("bibliography", "addbibresource")]
    ends = [cmd for cmd in commands if cmd.name == "end" and cmd.argument == "document"]
    if (
        len(ends) != 1
        or len(bib) > 1
        or any(cmd.name == "begin" and cmd.argument == "thebibliography" for cmd in commands)
    ):
        raise ServiceError(422, "paper_layout", "无法唯一确定参考文献位置，未写入。")
    if bib and bib[0].argument.removesuffix(".bib") != bib_path.removesuffix(".bib"):
        raise ServiceError(422, "paper_bib_target", "主稿引用的文献文件与目标不一致，未写入。")
    anchor = ends[0]
    if bib and bib[0].name == "bibliography":
        anchor = bib[0]
    quote = text[anchor.start : anchor.end]
    snippet = quote
    if bib and bib[0].name == "addbibresource":
        prints = list(re.finditer(r"\\printbibliography\b", masked))
        if len(prints) != 1:
            raise ServiceError(422, "paper_layout", "无法唯一确定文献列表位置，未写入。")
        quote = snippet = prints[0][0]
    if paragraph:
        if not bib:
            raise ServiceError(422, "paper_layout", "请先在稿件中指定参考文献文件。")
        sections = [cmd for cmd in commands if cmd.name == "section"]
        intro = [
            cmd
            for cmd in sections
            if cmd.argument.strip().lower() in ("引言", "introduction", "绪论")
        ]
        if len(intro) != 1:
            raise ServiceError(422, "paper_intro", "未找到唯一的引言章节，未写入。")
        start = intro[0].end
        end = next((cmd.start for cmd in sections if cmd.start >= start), anchor.start)
        paragraphs = []
        for part in re.finditer(r"\S[^\n]*(?:\n(?![ \t]*\n)[^\n]*)*", masked[start:end]):
            content = text[start + part.start() : start + part.end()].rstrip()
            if content and not content.startswith((r"\label", r"\begin", r"\end", r"\subsection")):
                paragraphs.append(content)
        number = (
            int(paragraph) if paragraph.isdigit() else "一二三四五六七八九".index(paragraph) + 1
        )
        if len(paragraphs) < number:
            raise ServiceError(422, "paper_paragraph", "未找到指定段落，未写入。")
        quote = paragraphs[number - 1]
        snippet = quote if rf"\cite{{{key}}}" in quote else quote + rf"~\cite{{{key}}}"
    else:
        cited = any(
            "cite" in cmd.name and key in [v.strip() for v in cmd.argument.split(",")]
            for cmd in commands
        )
        prefix = "" if cited else rf"\nocite{{{key}}}" + "\n"
        if not bib:
            if "biblatex" in masked:
                raise ServiceError(422, "paper_layout", "请先配置 biblatex 引用库。")
            if not any(cmd.name == "bibliographystyle" for cmd in commands):
                prefix += "\\bibliographystyle{plain}\n"
            prefix += "\\bibliography{" + bib_path.removesuffix(".bib") + "}\n"
        snippet = prefix + quote
    if text.count(quote) != 1 or len(quote) > 12000:
        raise ServiceError(422, "paper_anchor", "无法安全定位要编辑的原文，未写入。")
    return quote, snippet


def _add_reference(agent, literature, command):
    runner = paper_request_runner.get()
    if runner is None or literature is None:
        raise ServiceError(503, "paper_execution_unavailable", "当前无法访问文献库或论文。")
    title = command["title"].strip("《》 ")
    papers = [
        p for p in agent.store.list_papers(agent.user, scope="all").papers if p.title == title
    ]
    if len(papers) != 1 or papers[0].role not in ("owner", "editor"):
        raise ServiceError(422, "paper_scope_ambiguous", "找不到唯一可编辑的同名论文，未写入。")
    paper = papers[0]
    needle = command["item"].strip("《》 ").casefold().removeprefix("https://doi.org/")
    found = literature.store.list_items(query=needle, page_size=100)
    items = [
        item
        for item in found.items
        if needle
        in {
            (item.title or "").strip().casefold(),
            item.bibcode.casefold(),
            *(doi.casefold() for doi in item.doi),
        }
    ]
    if not needle or found.has_more or len(items) != 1:
        raise ServiceError(
            422, "reference_ambiguous", "请用唯一文献全名、DOI 或 bibcode 指定个人文献。"
        )
    item = items[0]
    raw, keys = export_bibtex(
        [item.model_copy(update={"tags": [], "note": ""})], journal_style="full_name"
    )
    key = keys[item.id]
    if (
        not re.fullmatch(r"[a-zA-Z0-9.:_+&/-]+", key)
        or len(raw) > 32000
        or re.search(r"\\[a-zA-Z@]|\\\^|\^\^", raw)
    ):
        raise ServiceError(422, "reference_unsafe", "文献含有需人工核对的 LaTeX 内容，未写入。")
    files = agent.store.list_all_text_files(paper.id, agent.user)
    bibs = [f for f in files if f["path"].lower().endswith(".bib")]
    main = next((f for f in files if f["is_main"]), None)
    target = bibs[0]["path"] if bibs else "references.bib"
    if (
        not main
        or not main["text_content"]
        or len(bibs) > 1
        or not re.fullmatch(r"[\w./-]+\.bib", target)
    ):
        raise ServiceError(422, "reference_layout", "请确认主稿和唯一的 BibTeX 文件。")
    try:
        entries = bibtex_entries(bibs[0]["text_content"] or "", strict=True) if bibs else []
        if [name for name, _ in bibtex_entries(raw, strict=True)] != [key]:
            raise ValueError
    except ValueError as exc:
        raise ServiceError(422, "reference_invalid", "无法解析文献库，未写入。") from exc
    existing = [block for name, block in entries if name.casefold() == key.casefold()]
    if existing and existing != [raw.strip()]:
        raise ServiceError(409, "reference_collision", "稿件中已有同键的不同文献记录，未写入。")
    quote, snippet = _reference_edit(main["text_content"], key, command["para"], target)
    if not existing:
        result = runner(
            paper.id,
            PaperHandoffApplyRequest(action="sync_bibtex", target_file=target, bibtex_entries=raw),
        )
        if result.get("skipped_keys"):
            raise ServiceError(409, "reference_changed", "引用库已变动，请重新核对后再试。")
    if quote != snippet:
        try:
            runner(
                paper.id,
                PaperHandoffApplyRequest(
                    action="insert_latex_draft",
                    target_file=main["path"],
                    quote_text=quote,
                    latex_snippet=snippet,
                ),
            )
        except ServiceError as exc:
            raise ServiceError(
                409, "reference_partial", "引用库已有该条目，主稿更新失败，请核对后重试。"
            ) from exc
    return {
        "status": "applied",
        "paper_id": str(paper.id),
        "url": f"/papers/{paper.id}",
        "message": f"《{title}》的 {target} 和 {main['path']} 已包含引用 {key}。",
        "citekey": key,
    }


def execute_paper_command(agent, message, project_id, *, literature=None):
    if reference := _REFERENCE.fullmatch(message):
        return _add_reference(agent, literature, reference)
    command = re.fullmatch(r"\s*(编辑论文|创建论文)《([^》\n]+)》\s*\n\s*(\{[\s\S]*\})\s*", message)
    if not command:
        return {
            "status": "missing_paper_scope",
            "message": "请写明目标，例如“请将个人文献库中的《文献全名》"
            "加入论文《论文全名》的参考文献”。"
            "其他操作请指定文件和实际内容。"
            "格式：编辑论文《标题》，下一行给出 JSON（action、target_file 和相应内容）；"
            "也可在论文协作页面直接编辑。",
        }
    runner = paper_request_runner.get()
    if runner is None:
        raise ServiceError(503, "paper_execution_unavailable", "当前无法执行论文操作。")
    try:
        fields = json.loads(command.group(3))
        if not isinstance(fields, dict) or any(k.startswith("ai_") for k in fields):
            raise ValueError("invalid fields")
        title = command.group(2)
        if command.group(1) == "创建论文":
            if set(fields) - set(PaperHandoffCreateRequest.model_fields) or any(
                key in fields for key in ("title", "project_id")
            ):
                raise ValueError("invalid fields")
            if fields.get("plot_run_id") and fields.get("plot_project_id") != project_id:
                raise ValueError("plot scope mismatch")
            payload = PaperHandoffCreateRequest.model_validate(
                {**fields, "title": title, "project_id": project_id}
            )
            return runner(None, payload)
        if "target_file" not in fields or set(fields) - set(PaperHandoffApplyRequest.model_fields):
            raise ValueError("missing target file or unknown field")
        if fields.get("plot_run_id") and fields.get("plot_project_id") != project_id:
            raise ValueError("plot scope mismatch")
        payload = PaperHandoffApplyRequest.model_validate(fields)
    except (ValueError, RecursionError, ValidationError) as exc:
        raise ServiceError(
            422, "paper_command_invalid", "请提供有效的论文操作、目标文件及完整内容。"
        ) from exc
    matches = [
        paper
        for paper in agent.store.list_papers(agent.user, scope="all").papers
        if paper.title == title
    ]
    if len(matches) != 1:
        raise ServiceError(422, "paper_scope_ambiguous", "找不到唯一匹配的协作论文，未写入。")
    return runner(matches[0].id, payload)
