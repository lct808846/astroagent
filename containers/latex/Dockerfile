ARG PYTHON_IMAGE=python@sha256:4766d8b510c428e595d74b9cc5bbb2fae8e26316fffb4adc89908d79aacd58a2
FROM ${PYTHON_IMAGE} AS latex-compiler

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DEBIAN_FRONTEND=noninteractive \
    TEXMFCNF=/etc/astroagent-latex: \
    HOME=/tmp \
    XDG_CACHE_HOME=/tmp/cache \
    TEXMFVAR=/tmp/texmf-var

# Install XeLaTeX, BibTeX, Chinese typesetting (xeCJK/ctex + Noto CJK / WenQuanYi fonts),
# and scientific/astronomy journal macro bundles (covering A&A aa.cls, txfonts, natbib, hyperref, etc.).
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        texlive-xetex \
        texlive-latex-base \
        texlive-latex-recommended \
        texlive-latex-extra \
        texlive-science \
        texlive-publishers \
        texlive-plain-generic \
        texlive-bibtex-extra \
        texlive-fonts-recommended \
        texlive-fonts-extra \
        texlive-lang-chinese \
        fonts-noto-cjk \
        fonts-wqy-zenhei \
        fontconfig \
    && fc-cache -fv \
    && rm -rf /var/lib/apt/lists/*

# Enforce strict TeX security policy: no shell-escape, no parent/absolute read or write.
RUN mkdir -p /etc/astroagent-latex /app/worker /var/lib/astroagent-latex \
    && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin astroagent

COPY containers/latex/texmf.cnf /etc/astroagent-latex/texmf.cnf
COPY src/astroagent/latex_diagnostics.py /app/worker/latex_diagnostics.py
COPY src/astroagent/latex_worker.py /app/worker/latex_worker.py

RUN chmod 0644 /etc/astroagent-latex/texmf.cnf /app/worker/latex_diagnostics.py /app/worker/latex_worker.py \
    && touch /var/lib/astroagent-latex/.volume \
    && chown -R 10001:10001 /var/lib/astroagent-latex

USER 10001:10001
WORKDIR /tmp
ENTRYPOINT ["python", "/app/worker/latex_worker.py"]
