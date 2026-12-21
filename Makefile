PYTHON ?= python3
export TMPDIR := $(CURDIR)/.local/tmp
export CLANG_MODULE_CACHE_PATH := $(TMPDIR)/clang
export SWIFT_MODULECACHE_PATH := $(TMPDIR)/swift
export PYTHONDONTWRITEBYTECODE := 1
TOOLS = scripts/coach_tools/mactl scripts/coach_tools/ocr scripts/coach_tools/window_info scripts/mobile/game

.PHONY: build test
build: $(TOOLS)

$(TOOLS): %: %.swift | .local/tmp
	swiftc -O "$<" -o "$@"

.local/tmp:
	mkdir -p .local/tmp

test: build
	PYTHONPATH=scripts $(PYTHON) -B -m unittest discover -s tests
ifneq ($(wildcard .local/tests/test_*.py),)
	PYTHONPATH=scripts:tests:.local $(PYTHON) -B -m unittest discover -s .local/tests
endif
