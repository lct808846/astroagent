# Multi-language network-disabled scientific sandbox image (V2.7 M3).
FROM python@sha256:4766d8b510c428e595d74b9cc5bbb2fae8e26316fffb4adc89908d79aacd58a2
LABEL org.astroagent.sandbox-protocol="1"

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        gcc g++ gfortran r-base-core \
        fonts-noto-cjk fonts-wqy-zenhei libreoffice-writer \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
        numpy==2.2.6 \
        scipy==1.15.2 \
        matplotlib==3.10.3 \
        astropy==7.0.1 \
        pandas==2.2.3 \
        nbformat==5.10.4 \
        Pillow==11.2.1 \
        python-pptx==1.0.2 \
        python-docx==1.1.2 \
        openpyxl==3.1.5 \
        reportlab==4.4.1 \
        pypdf==5.5.0 \
        sympy==1.14.0 \
        scikit-learn==1.6.1 \
        markdown==3.8

COPY sandbox_worker.py /opt/sandbox_worker.py
USER 65532:65532
WORKDIR /output
