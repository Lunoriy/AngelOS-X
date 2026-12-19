# ============================================================================
#  AngelOS! – Build-Einstieg
# ============================================================================

SHELL := /bin/bash
ROOT  := $(CURDIR)

PKG_CONFIG ?= pkg-config
CC         ?= cc
CFLAGS     ?= -O2 -std=c11 -Wall -Wextra -Wno-unused-parameter

.DEFAULT_GOAL := help

.PHONY: help check check-patches assets media splash angelbootd kernel kernel-source keys repo keyring iso iso-repo run clean

help:
	@echo "AngelOS! 1.0 (Auriel) – Build-Ziele"
	@echo ""
	@echo "  make check        Syntax- und Konsistenzprüfungen"
	@echo "  make check-patches  Check kernel patches against the vendored Linux 7.3.5 tree"
	@echo "  make assets       Banner importieren, Emblem/Wortmarke ausschneiden"
	@echo "  make media        MP4-Hintergrund und Startsound erzeugen"
	@echo "  make splash       Nur ein neues Boot-Banner importieren (SPLASH=<datei>)"
	@echo "  make angelbootd   DRM-Overlay-Daemon kompilieren"
	@echo "  make kernel        Build AngelOS! Kernel 1.0 (Fable)"
	@echo "  make kernel-source Reassemble the vendored kernel source archive"
	@echo "  make keys         Repository-Signaturschlüssel erzeugen/exportieren"
	@echo "  make repo         optionales Update-Repository bauen und signieren"
	@echo "  make keyring      angelos-keyring-Paket bauen"
	@echo "  make iso         Offline-Installer-ISO mit AngelOS! Kernel bauen"
	@echo "  make iso-repo    Kernel + Basis-/Zusatzpakete in die ISO laden"
	@echo "  make run         ISO in QEMU starten (UEFI)"
	@echo "  make clean       Build-Artefakte entfernen"

check:
	./tools/check.sh

check-patches:
	./tools/check-patches.sh

assets:
	python3 tools/make-branding.py

media:
	python3 tools/make-media.py

splash:
	@if [ -z "$(SPLASH)" ]; then \
		echo "Aufruf: make splash SPLASH=branding/boot-splash.png"; \
		exit 1; \
	fi
	python3 tools/splash-import.py "$(SPLASH)" --themes all

angelbootd:
	mkdir -p build
	$(CC) $(CFLAGS) $(shell $(PKG_CONFIG) --cflags libdrm) \
		-o build/angelbootd src/angelbootd/angelbootd.c \
		$(shell $(PKG_CONFIG) --libs libdrm)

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

keyring: keys
	mkdir -p profile/repo
	cp keys/angelos-repo.asc keyring/
	cd keyring && makepkg -sf --noconfirm
	cp keyring/angelos-keyring-*.pkg.tar.zst profile/repo/ 2>/dev/null || true
	cd profile/repo && repo-add angelos.db.tar.zst angelos-keyring-*.pkg.tar.zst 2>/dev/null || true

iso: assets media angelbootd iso-repo
	./build.sh

# Das Offline-Repository enthält den AngelOS! Kernel und den kompletten
# Ziel-Paketbaum. Es wird nur beim ISO-Build benötigt; die Installation selbst
# läuft ohne Netzwerk. Der Skript startet für pacman selbst per sudo neu.
iso-repo: kernel
	./tools/make-iso-repo.sh

run:
	./tools/run-iso.sh

clean:
	rm -rf build out work
	rm -rf kernel/src kernel/pkg kernel/*.pkg.tar.zst kernel/linux-*.tar.xz
	rm -rf profile/repo profile/pacman.conf
	rm -rf profile/airootfs/usr/share/angelos/repo
	rm -f profile/airootfs/usr/local/bin/angelbootd
	rm -rf profile/airootfs/usr/share/angelos/splash/*/logo.rgba
	rm -f profile/airootfs/usr/share/angelos/splash/*/banner.rgba
	rm -rf branding/__pycache__ tools/__pycache__
	rm -f branding/boot-splash-preview.png branding/angelos-logo.png branding/angelos-wordmark.png
