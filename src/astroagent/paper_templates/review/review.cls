% Self-contained review-paper class for offline XeLaTeX.
\NeedsTeXFormat{LaTeX2e}
\ProvidesClass{review}[2026/12/26 AstroAgent review-style manuscript class]

\LoadClass[11pt,a4paper,onecolumn]{article}

\RequirePackage[a4paper,top=24mm,bottom=24mm,left=22mm,right=22mm]{geometry}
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
\titleformat{\section}{\normalfont\Large\bfseries}{\thesection}{0.8em}{}
\titleformat{\subsection}{\normalfont\large\bfseries}{\thesubsection}{0.6em}{}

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
\newcommand{\reviewabstract}[1]{\gdef\@abstracttext{#1}}

\pagestyle{fancy}
\fancyhf{}
\fancyhead[L]{\footnotesize\textit{Annual Review (Draft)}}
\fancyhead[R]{\footnotesize\textit{\@authorrunning: \@titlerunning}}
\fancyfoot[C]{\footnotesize\thepage}
\renewcommand{\headrulewidth}{0.4pt}

\renewcommand{\maketitle}{%
  {\noindent\footnotesize\textsc{Annual Review of Astronomy and Astrophysics} \hfill AstroAgent Review Draft\par}
  \vspace{2mm}\hrule\vspace{5mm}
  \begin{center}
    {\LARGE\bfseries \@title \par}
    \vspace{3mm}
    {\large \@author \par}
    \vspace{2mm}
    {\normalsize\itshape \@institute \par}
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
  \hrule\vspace{6mm}
}

\newenvironment{acknowledgements}{%
  \section*{Acknowledgements}%
  \small
}{\par}
