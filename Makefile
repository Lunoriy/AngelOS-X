# ============================================================================
#  AngelOS! - build entry
# ============================================================================

SHELL := /bin/bash
ROOT  := $(CURDIR)

PKG_CONFIG ?= pkg-config
CC         ?= cc
CFLAGS     ?= -O2 -std=c11 -Wall -Wextra -Wno-unused-parameter

.DEFAULT_GOAL := help

.PHONY: help test check-patches assets media splash angelbootd suite kernel kernel-source keys repo keyring iso iso-repo clean

help:
	@echo "AngelOS! 1.0 (Auriel) - build targets"
	@echo ""
	@echo "  make test         run all project tests through tools/run-tests.py"
	@echo "  make check-patches  check kernel patches offline against Linux 7.3.5"
	@echo "  make assets       import banner, cut out emblem/wordmark"
	@echo "  make media        create MP4 background and startup sound"
	@echo "  make splash       import only a new boot banner (SPLASH=<file>)"
	@echo "  make angelbootd   compile DRM overlay daemon"
	@echo "  make suite        build angelos-suite package and add it to profile/repo"
	@echo "  make kernel       build AngelOS! Kernel 1.0 (Fable)"
	@echo "  make kernel-source assemble bundled kernel source archive"
	@echo "  make keys         create/export repository signing key"
	@echo "  make repo         build and sign optional update repository"
	@echo "  make keyring      build angelos-keyring package"
	@echo "  make iso         build offline installer ISO with AngelOS! kernel"
	@echo "  make iso-repo    load suite + kernel + base/extra packages into the ISO"
	@echo "  make clean       remove build artifacts"

test:
	python3 tools/run-tests.py

check-patches:
	./tools/check-patches.sh

assets:
	python3 tools/make-branding.py

media:
	python3 tools/make-media.py

splash:
	@if [ -z "$(SPLASH)" ]; then \
		echo "Usage: make splash SPLASH=branding/boot-splash.png"; \
		exit 1; \
	fi
	python3 tools/splash-import.py "$(SPLASH)" --themes all

angelbootd:
	mkdir -p build
	$(CC) $(CFLAGS) $(shell $(PKG_CONFIG) --cflags libdrm) \
		-o build/angelbootd src/angelbootd/angelbootd.c \
		$(shell $(PKG_CONFIG) --libs libdrm)

# The AngelOS! suite (bar, launcher, shell, installer, players, configs) is a
# real package built from packages/angelos-suite. The ISO profile no longer
# carries these files loose.
suite:
	cd packages/angelos-suite && makepkg -f --noconfirm --nodeps
	mkdir -p profile/repo
	cp packages/angelos-suite/angelos-suite-*.pkg.tar.zst profile/repo/
	@if [[ -f profile/repo/angelos-local.db.tar.zst ]]; then \
	  (cd profile/repo && repo-add angelos-local.db.tar.zst angelos-suite-*.pkg.tar.zst >/dev/null); \
	fi

kernel-source:
	bash kernel/source/assemble.sh

kernel: kernel-source
	cd kernel && makepkg -sf --cleanbuild --noconfirm

keys:
	./tools/sign-repo.sh init
	./tools/sign-repo.sh export

repo: kernel
	mkdir -p profile/repo
	cp kernel/linux-angel-*.pkg.tar.zst profile/repo/
	cd profile/repo && repo-add angelos.db.tar.zst linux-angel-*.pkg.tar.zst
	./tools/sign-repo.sh sign

keyring:
	mkdir -p profile/repo
	cp keys/angelos-repo.asc keyring/
	cd keyring && makepkg -sf --noconfirm --skippgpcheck
	cp keyring/angelos-keyring-*.pkg.tar.zst profile/repo/ 2>/dev/null || true
	cd profile/repo && repo-add angelos.db.tar.zst angelos-keyring-*.pkg.tar.zst 2>/dev/null || true

iso: assets media angelbootd iso-repo
	./build.sh

# The offline repository contains the AngelOS! suite, the AngelOS! kernel and
# the complete target package tree. It is needed only for the ISO build; the
# installation itself runs without network. The script re-runs itself with
# sudo for pacman.
iso-repo: suite kernel
	./tools/make-iso-repo.sh

clean:
	rm -rf build out work
	rm -rf kernel/src kernel/pkg kernel/*.pkg.tar.zst kernel/linux-*.tar.xz kernel/linux-*.tar.xz.tmp
	rm -rf packages/angelos-suite/src packages/angelos-suite/pkg
	rm -f packages/angelos-suite/angelos-suite-*.pkg.tar.zst
	rm -rf profile/repo profile/pacman.conf
	rm -rf profile/airootfs/usr/share/angelos/repo
	rm -f profile/airootfs/usr/local/bin/angelbootd
	rm -rf profile/airootfs/usr/share/angelos/splash/*/logo.rgba
	rm -f profile/airootfs/usr/share/angelos/splash/*/banner.rgba
	rm -rf branding/__pycache__ tools/__pycache__
	rm -f branding/boot-splash-preview.png branding/angelos-logo.png branding/angelos-wordmark.png
