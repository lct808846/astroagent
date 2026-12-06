% Self-contained RAA-compatible astronomy manuscript class for offline XeLaTeX.
\NeedsTeXFormat{LaTeX2e}
\ProvidesClass{raa}[2026/12/06 Siderfolio RAA-compatible astronomy journal class]

\LoadClass[10pt,twocolumn,a4paper]{article}

\RequirePackage[a4paper,top=22mm,bottom=22mm,left=16mm,right=16mm,columnsep=6mm]{geometry}
\RequirePackage{amsmath,amssymb}
\RequirePackage{graphicx}
\RequirePackage{booktabs}
\RequirePackage{natbib}
\RequirePackage{fancyhdr}
\RequirePackage{titlesec}
\RequirePackage{caption}
\RequirePackage[colorlinks=true,linkcolor=blue,citecolor=blue,urlcolor=blue]{hyperref}

\bibpunct{(}{)}{;}{a}{}{,}
\captionsetup{font=small,labelfont=bf}
\titleformat{\section}{\normalfont\large\bfseries}{\thesection}{0.6em}{}
\titleformat{\subsection}{\normalfont\normalsize\bfseries}{\thesubsection}{0.5em}{}

% Standard ADS / AASTeX journal abbreviation macros
\providecommand{\aj}{AJ}
\providecommand{\araa}{ARA\&A}
\providecommand{\apj}{ApJ}
\providecommand{\apjl}{ApJL}
\providecommand{\apjs}{ApJS}
\providecommand{\aap}{A\&A}
\providecommand{\aaps}{A\&AS}
\providecommand{\mnras}{MNRAS}
\providecommand{\pasp}{PASP}
\providecommand{\pasj}{PASJ}
\providecommand{\raa}{RAA}
\providecommand{\cjaa}{ChJAA}
\providecommand{\nat}{Nature}
\providecommand{\sci}{Science}
\providecommand{\ssr}{Space Sci. Rev.}
\providecommand{\icarus}{Icarus}

\newcommand{\@titlerunning}{}
\newcommand{\@authorrunning}{}
\newcommand{\@institute}{}
\newcommand{\@keywords}{}
\newcommand{\@abstracttext}{}
\newcommand{\@emailaddr}{}
\newcommand{\titlerunning}[1]{\gdef\@titlerunning{#1}}
\newcommand{\authorrunning}[1]{\gdef\@authorrunning{#1}}
\newcommand{\institute}[1]{\gdef\@institute{#1}}
\newcommand{\keywords}[1]{\gdef\@keywords{#1}}
\newcommand{\email}[1]{\gdef\@emailaddr{#1}}
\newcommand{\inst}[1]{\textsuperscript{#1}}
\newcommand{\raaabstract}[1]{\gdef\@abstracttext{#1}}

\pagestyle{fancy}
\fancyhf{}
\fancyhead[L]{\footnotesize\textit{Research in Astronomy and Astrophysics (Draft)}}
\fancyhead[R]{\footnotesize\textit{\@authorrunning: \@titlerunning}}
\fancyfoot[C]{\footnotesize\thepage}
\renewcommand{\headrulewidth}{0.4pt}

\renewcommand{\maketitle}{%
  \twocolumn[%
    \begin{@twocolumnfalse}
      \vspace*{-6mm}
      {\noindent\footnotesize\textsc{Research in Astronomy and Astrophysics} \hfill Siderfolio Manuscript Draft\par}
      \vspace{2mm}\hrule\vspace{4mm}
      \begin{center}
        {\Large\bfseries \@title \par}
        \vspace{3mm}
        {\normalsize \@author \par}
        \vspace{2mm}
        {\small\itshape \@institute \par}
        \ifx\@emailaddr\@empty\else
          \vspace{1mm}{\footnotesize E-mail: \texttt{\@emailaddr}\par}
        \fi
      \end{center}
      \vspace{3mm}
      \ifx\@abstracttext\@empty\else
        \noindent\textbf{Abstract}\quad \@abstracttext\par
        \vspace{2mm}
      \fi
      \ifx\@keywords\@empty\else
        \noindent\textbf{Key words:}\quad \@keywords\par
        \vspace{3mm}
      \fi
      \hrule\vspace{5mm}
    \end{@twocolumnfalse}%
  ]%
}

\newenvironment{acknowledgements}{%
  \section*{Acknowledgements}%
  \small
}{\par}
