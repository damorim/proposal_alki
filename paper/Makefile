# Build the paper PDF.  `make` builds main.pdf; `make clean` removes build files;
# `make watch` rebuilds on every save (needs latexmk).

MAIN    := main
TEXS    := $(wildcard *.tex)
BIB     := refs.bib
LATEXMK := $(shell command -v latexmk 2>/dev/null)

.PHONY: all watch clean

all: $(MAIN).pdf

ifneq ($(LATEXMK),)
# Preferred path: latexmk resolves the pdflatex/bibtex rerun loop itself.
$(MAIN).pdf: $(TEXS) $(BIB)
	latexmk -pdf -interaction=nonstopmode -halt-on-error $(MAIN).tex

watch:
	latexmk -pdf -pvc -interaction=nonstopmode $(MAIN).tex
else
# Fallback: explicit pdflatex -> bibtex -> pdflatex x2.
$(MAIN).pdf: $(TEXS) $(BIB)
	pdflatex -interaction=nonstopmode -halt-on-error $(MAIN).tex
	-bibtex $(MAIN)
	pdflatex -interaction=nonstopmode -halt-on-error $(MAIN).tex
	pdflatex -interaction=nonstopmode -halt-on-error $(MAIN).tex

watch:
	@echo "latexmk not found; install it for 'make watch' (e.g. tlmgr install latexmk)."
endif

clean:
ifneq ($(LATEXMK),)
	latexmk -C
else
	rm -f $(MAIN).aux $(MAIN).bbl $(MAIN).blg $(MAIN).log $(MAIN).out \
	      $(MAIN).toc $(MAIN).fls $(MAIN).fdb_latexmk
endif
	rm -f $(MAIN).pdf
