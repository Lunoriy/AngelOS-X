// SPDX-License-Identifier: GPL-2.0-only
/*
 * angelbootd – AngelBoot Splash-Overlay für AngelOS!
 *
 * Zeichnet das AngelOS!-Logo als transparente DRM-Overlay-Ebene über die
 * laufende Framebuffer-Konsole. Die echten Kernel-Meldungen bleiben sichtbar,
 * das Logo liegt mit Alpha-Transparenz darüber – ohne Plymouth und ohne
 * verdeckten Text.
 *
 * Unterstützt wird jedes DRM-Gerät mit einer Overlay-Ebene, die
 * DRM_FORMAT_ARGB8888 und Skalierung beherrscht (amdgpu, i915, virtio-gpu, …).
 * Fehlt eine solche Ebene, beendet sich der Daemon mit Status 3; der Boot
 * läuft dann einfach ohne Overlay weiter.
 */

#define _GNU_SOURCE

#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#include <drm_fourcc.h>
#include <xf86drm.h>
#include <xf86drmMode.h>

#define ANGEL_COMPLETE_FILE "/run/angelos/boot-complete"
#define ANGEL_DEFAULT_LOGO "/usr/share/angelos/splash/dark-angel/logo.rgba"
#define ANGEL_MAX_DIM 4096

static volatile sig_atomic_t g_stop = 0;
static int g_quiet = 0;

struct image {
	uint32_t width;
	uint32_t height;
	uint8_t *rgba;
};

struct target {
	int fd;
	uint32_t crtc_id;
	uint32_t plane_id;
	uint32_t width;
	uint32_t height;
};

static void on_signal(int sig)
{
	(void)sig;
	g_stop = 1;
}

static void note(const char *fmt, ...)
{
	va_list args;

	if (g_quiet)
		return;
	va_start(args, fmt);
	vfprintf(stderr, fmt, args);
	va_end(args);
}

/* ------------------------------------------------------------------------- */
/* Bild laden                                                                */
/* ------------------------------------------------------------------------- */

static int image_load(const char *path, struct image *img)
{
	FILE *file;
	char magic[4];
	uint32_t dims[2];
	size_t size;

	memset(img, 0, sizeof(*img));
	file = fopen(path, "rb");
	if (!file)
		return -1;

	if (fread(magic, 1, sizeof(magic), file) != sizeof(magic) ||
	    memcmp(magic, "ANGR", 4) != 0)
		goto fail;

	if (fread(dims, sizeof(uint32_t), 2, file) != 2)
		goto fail;

	img->width = dims[0];
	img->height = dims[1];
	if (img->width == 0 || img->height == 0 ||
	    img->width > ANGEL_MAX_DIM || img->height > ANGEL_MAX_DIM)
		goto fail;

	size = (size_t)img->width * img->height * 4;
	img->rgba = malloc(size);
	if (!img->rgba)
		goto fail;

	if (fread(img->rgba, 1, size, file) != size) {
		free(img->rgba);
		img->rgba = NULL;
		goto fail;
	}

	fclose(file);
	return 0;

fail:
	fclose(file);
	return -1;
}

/* ------------------------------------------------------------------------- */
/* Konfiguration lesen                                                       */
/* ------------------------------------------------------------------------- */

static void config_value(const char *path, const char *key, char *out, size_t len)
{
	FILE *file;
	char line[512];

	out[0] = '\0';
	file = fopen(path, "r");
	if (!file)
		return;

	while (fgets(line, sizeof(line), file)) {
		size_t n = strlen(line);
		char *value;

		if (n && line[n - 1] == '\n')
			line[n - 1] = '\0';
		if (line[0] == '#' || strncmp(line, key, strlen(key)) != 0)
			continue;
		if (line[strlen(key)] != '=')
			continue;

		value = line + strlen(key) + 1;
		if (*value == '"') {
			value++;
			char *end = strrchr(value, '"');
			if (end)
				*end = '\0';
		}
		snprintf(out, len, "%s", value);
		break;
	}
	fclose(file);
}

/* ------------------------------------------------------------------------- */
/* DRM-Hilfen                                                                */
/* ------------------------------------------------------------------------- */

static int plane_is_overlay(int fd, uint32_t plane_id)
{
	drmModeObjectProperties *props;
	int result = 0;
	uint32_t i;

	props = drmModeObjectGetProperties(fd, plane_id, DRM_MODE_OBJECT_PLANE);
	if (!props)
		return 0;

	for (i = 0; i < props->count_props && !result; i++) {
		drmModePropertyRes *prop = drmModeGetProperty(fd, props->props[i]);
		int e;

		if (!prop)
			continue;
		if (strcmp(prop->name, "type") == 0) {
			for (e = 0; e < prop->count_enums; e++) {
				if (prop->enums[e].value == props->prop_values[i] &&
				    strcmp(prop->enums[e].name, "Overlay") == 0) {
					result = 1;
					break;
				}
			}
		}
		drmModeFreeProperty(prop);
	}
	drmModeFreeObjectProperties(props);
	return result;
}

static int plane_has_format(int fd, uint32_t plane_id)
{
	drmModePlane *plane = drmModeGetPlane(fd, plane_id);
	uint32_t i;
	int found = 0;

	if (!plane)
		return 0;
	for (i = 0; i < plane->count_formats; i++) {
		if (plane->formats[i] == DRM_FORMAT_ARGB8888) {
			found = 1;
			break;
		}
	}
	drmModeFreePlane(plane);
	return found;
}

static int set_prop(int fd, uint32_t object, uint32_t type, const char *name,
		    uint64_t value)
{
	drmModeObjectProperties *props;
	int found = -1;
	uint32_t i;

	props = drmModeObjectGetProperties(fd, object, type);
	if (!props)
		return -1;

	for (i = 0; i < props->count_props && found < 0; i++) {
		drmModePropertyRes *prop = drmModeGetProperty(fd, props->props[i]);

		if (!prop)
			continue;
		if (strcmp(prop->name, name) == 0 &&
		    drmModeObjectSetProperty(fd, object, type, prop->prop_id, value) == 0)
			found = 0;
		drmModeFreeProperty(prop);
	}
	drmModeFreeObjectProperties(props);
	return found;
}

static int set_enum_prop(int fd, uint32_t object, uint32_t type,
			 const char *name, const char *value)
{
	drmModeObjectProperties *props;
	int found = -1;
	uint32_t i;

	props = drmModeObjectGetProperties(fd, object, type);
	if (!props)
		return -1;

	for (i = 0; i < props->count_props && found < 0; i++) {
		drmModePropertyRes *prop = drmModeGetProperty(fd, props->props[i]);
		int e;

		if (!prop)
			continue;
		if (strcmp(prop->name, name) != 0) {
			drmModeFreeProperty(prop);
			continue;
		}
		for (e = 0; e < prop->count_enums; e++) {
			if (strcmp(prop->enums[e].name, value) == 0 &&
			    drmModeObjectSetProperty(fd, object, type, prop->prop_id,
						     prop->enums[e].value) == 0)
				found = 0;
		}
		drmModeFreeProperty(prop);
	}
	drmModeFreeObjectProperties(props);
	return found;
}

static int find_target(struct target *t)
{
	int card;

	memset(t, 0, sizeof(*t));
	t->fd = -1;

	for (card = 0; card < 16 && t->fd < 0; card++) {
		char path[32];
		int fd, c, j;
		drmModeRes *res;
		drmModePlaneRes *planes;
		int found = 0;

		snprintf(path, sizeof(path), "/dev/dri/card%d", card);
		fd = open(path, O_RDWR | O_CLOEXEC);
		if (fd < 0)
			continue;

		drmSetClientCap(fd, DRM_CLIENT_CAP_UNIVERSAL_PLANES, 1);

		res = drmModeGetResources(fd);
		planes = drmModeGetPlaneResources(fd);
		if (!res || !planes || res->count_crtcs <= 0) {
			if (res)
				drmModeFreeResources(res);
			if (planes)
				drmModeFreePlaneResources(planes);
			close(fd);
			continue;
		}

		for (c = 0; c < res->count_connectors && !found; c++) {
			drmModeConnector *conn = drmModeGetConnector(fd, res->connectors[c]);
			drmModeCrtc *crtc = NULL;
			uint32_t crtc_id = 0;
			int idx = 0, k;

			if (!conn)
				continue;
			if (conn->connection != DRM_MODE_CONNECTED || conn->count_modes == 0) {
				drmModeFreeConnector(conn);
				continue;
			}

			if (conn->encoder_id) {
				drmModeEncoder *enc = drmModeGetEncoder(fd, conn->encoder_id);

				if (enc) {
					crtc_id = enc->crtc_id;
					drmModeFreeEncoder(enc);
				}
			}
			if (!crtc_id)
				crtc_id = res->crtcs[0];

			for (k = 0; k < res->count_crtcs; k++) {
				if (res->crtcs[k] == crtc_id)
					idx = k;
			}
			crtc = drmModeGetCrtc(fd, crtc_id);
			if (!crtc) {
				drmModeFreeConnector(conn);
				continue;
			}

			for (j = 0; j < (int)planes->count_planes && !found; j++) {
				drmModePlane *plane = drmModeGetPlane(fd, planes->planes[j]);

				if (!plane)
					continue;
				if ((plane->possible_crtcs & (1u << idx)) &&
				    plane_is_overlay(fd, plane->plane_id) &&
				    plane_has_format(fd, plane->plane_id)) {
					t->fd = fd;
					t->crtc_id = crtc_id;
					t->plane_id = plane->plane_id;
					t->width = crtc->mode.hdisplay;
					t->height = crtc->mode.vdisplay;
					found = 1;
				}
				drmModeFreePlane(plane);
			}

			drmModeFreeCrtc(crtc);
			drmModeFreeConnector(conn);
		}

		drmModeFreePlaneResources(planes);
		drmModeFreeResources(res);

		if (!found)
			close(fd);
	}

	return t->fd >= 0 ? 0 : -1;
}

/* ------------------------------------------------------------------------- */
/* Overlay zeichnen                                                          */
/* ------------------------------------------------------------------------- */

static int create_argb_buffer(int fd, const struct image *img, uint32_t *fb_id,
			      uint32_t *stride, void **mapping, uint64_t *size,
			      uint32_t *handle)
{
	struct drm_mode_create_dumb create = { 0 };
	struct drm_mode_map_dumb map = { 0 };
	uint8_t *dst;
	uint32_t x, y;

	create.width = img->width;
	create.height = img->height;
	create.bpp = 32;

	if (drmIoctl(fd, DRM_IOCTL_MODE_CREATE_DUMB, &create) < 0)
		return -1;

	if (drmModeAddFB(fd, img->width, img->height, 24, 32, create.pitch,
			 create.handle, fb_id) < 0) {
		struct drm_mode_destroy_dumb destroy = { .handle = create.handle };

		drmIoctl(fd, DRM_IOCTL_MODE_DESTROY_DUMB, &destroy);
		return -1;
	}

	map.handle = create.handle;
	if (drmIoctl(fd, DRM_IOCTL_MODE_MAP_DUMB, &map) < 0)
		return -1;

	*mapping = mmap(NULL, create.size, PROT_READ | PROT_WRITE, MAP_SHARED,
			fd, map.offset);
	if (*mapping == MAP_FAILED) {
		*mapping = NULL;
		return -1;
	}

	*stride = create.pitch;
	*size = create.size;
	*handle = create.handle;

	/* RGBA -> BGRA, dabei Alpha vormultiplizieren. */
	dst = *mapping;
	for (y = 0; y < img->height; y++) {
		const uint8_t *src = img->rgba + (size_t)y * img->width * 4;
		uint8_t *out = dst + (size_t)y * create.pitch;

		for (x = 0; x < img->width; x++) {
			uint32_t a = src[3];
			out[0] = (uint8_t)((src[2] * a + 127) / 255);
			out[1] = (uint8_t)((src[1] * a + 127) / 255);
			out[2] = (uint8_t)((src[0] * a + 127) / 255);
			out[3] = (uint8_t)a;
			src += 4;
			out += 4;
		}
	}

	return 0;
}

static void sleep_ms(long ms)
{
	struct timespec ts;

	ts.tv_sec = ms / 1000;
	ts.tv_nsec = (ms % 1000) * 1000000L;
	nanosleep(&ts, NULL);
}

static int draw_overlay(const struct target *t, const struct image *img,
			uint32_t fb_id, uint32_t stride, double alpha)
{
	uint32_t dest_w, dest_h, dest_x, dest_y;
	uint32_t src_w = img->width << 16;
	uint32_t src_h = img->height << 16;

	/* Logo höchstens 42 % der Bildschirmbreite einnehmen lassen. */
	if (img->width * 100 > t->width * 42) {
		dest_w = t->width * 42 / 100;
		dest_h = (uint32_t)((uint64_t)img->height * dest_w / img->width);
	} else {
		dest_w = img->width;
		dest_h = img->height;
	}

	dest_x = (t->width > dest_w) ? (t->width - dest_w) / 2 : 0;
	dest_y = t->height / 14;

	if (set_enum_prop(t->fd, t->plane_id, DRM_MODE_OBJECT_PLANE,
			  "pixel blend mode", "Pre-multiplied") < 0)
		note("angelbootd: Hinweis: keine 'pixel blend mode'-Eigenschaft\n");

	/* Einblenden */
	for (int step = 0; step <= 12; step++) {
		uint64_t value = (uint64_t)(65535.0 * alpha * step / 12.0);

		set_prop(t->fd, t->plane_id, DRM_MODE_OBJECT_PLANE, "alpha", value);
		if (drmModeSetPlane(t->fd, t->plane_id, t->crtc_id, fb_id, 0,
				    dest_x, dest_y, dest_w, dest_h,
				    0, 0, src_w, src_h) < 0) {
			note("angelbootd: drmModeSetPlane fehlgeschlagen: %s\n",
			     strerror(errno));
			return -1;
		}
		sleep_ms(24);
	}

	(void)stride;
	return 0;
}

static void clear_overlay(const struct target *t)
{
	drmModeSetPlane(t->fd, t->plane_id, t->crtc_id, 0, 0,
			0, 0, 0, 0, 0, 0, 0, 0);
}

static void wait_for_completion(int timeout_seconds)
{
	int ticks = timeout_seconds * 10;

	while (!g_stop && ticks-- > 0) {
		if (access(ANGEL_COMPLETE_FILE, F_OK) == 0)
			break;
		sleep_ms(100);
	}
}

static void usage(FILE *stream)
{
	fprintf(stream,
		"angelbootd – AngelBoot Splash-Overlay\n\n"
		"  angelbootd [--config /etc/angelos/boot.conf] [--logo PFAD]\n"
		"             [--alpha 0.0-1.0] [--timeout SEKUNDEN]\n"
		"             [--once] [--check] [--quiet]\n");
}

int main(int argc, char **argv)
{
	struct target target;
	struct image image;
	const char *config = "/etc/angelos/boot.conf";
	const char *logo = NULL;
	double alpha = 0.65;
	int timeout = 45;
	int once = 0, check = 0;
	int rc = 0;
	uint32_t fb_id = 0, handle = 0, stride = 0;
	void *mapping = NULL;
	uint64_t size = 0;
	char theme[64];
	char alpha_text[32];

	for (int i = 1; i < argc; i++) {
		if (strcmp(argv[i], "--config") == 0 && i + 1 < argc)
			config = argv[++i];
		else if (strcmp(argv[i], "--logo") == 0 && i + 1 < argc)
			logo = argv[++i];
		else if (strcmp(argv[i], "--alpha") == 0 && i + 1 < argc)
			alpha = atof(argv[++i]);
		else if (strcmp(argv[i], "--timeout") == 0 && i + 1 < argc)
			timeout = atoi(argv[++i]);
		else if (strcmp(argv[i], "--once") == 0)
			once = 1;
		else if (strcmp(argv[i], "--check") == 0)
			check = 1;
		else if (strcmp(argv[i], "--quiet") == 0)
			g_quiet = 1;
		else if (strcmp(argv[i], "--help") == 0 || strcmp(argv[i], "-h") == 0) {
			usage(stdout);
			return 0;
		} else {
			usage(stderr);
			return 2;
		}
	}

	if (find_target(&target) < 0) {
		note("angelbootd: keine nutzbare Overlay-Ebene gefunden – "
		     "der Boot läuft ohne Logo weiter.\n");
		return 3;
	}

	if (check) {
		printf("overlay plane %u auf CRTC %u (%ux%u)\n",
		       target.plane_id, target.crtc_id, target.width, target.height);
		close(target.fd);
		return 0;
	}

	if (!logo) {
		static char theme_path[512];

		config_value(config, "SPLASH_THEME", theme, sizeof(theme));
		if (theme[0] == '\0')
			snprintf(theme, sizeof(theme), "dark-angel");

		/* Importiertes Banner hat Vorrang vor dem generierten Emblem. */
		snprintf(theme_path, sizeof(theme_path),
			 "/usr/share/angelos/splash/%s/banner.rgba", theme);
		if (access(theme_path, R_OK) != 0)
			snprintf(theme_path, sizeof(theme_path),
				 "/usr/share/angelos/splash/%s/logo.rgba", theme);
		logo = theme_path;

		config_value(config, "SPLASH_ALPHA", alpha_text, sizeof(alpha_text));
		if (alpha_text[0] != '\0')
			alpha = atof(alpha_text);
	}

	if (alpha < 0.0)
		alpha = 0.0;
	if (alpha > 1.0)
		alpha = 1.0;

	if (image_load(logo, &image) < 0) {
		note("angelbootd: Logo %s nicht lesbar – kein Overlay.\n", logo);
		close(target.fd);
		return 3;
	}

	if (create_argb_buffer(target.fd, &image, &fb_id, &stride, &mapping,
			       &size, &handle) < 0) {
		note("angelbootd: Framebuffer konnte nicht angelegt werden: %s\n",
		     strerror(errno));
		free(image.rgba);
		close(target.fd);
		return 3;
	}

	struct sigaction sa = { 0 };

	sa.sa_handler = on_signal;
	sigaction(SIGTERM, &sa, NULL);
	sigaction(SIGINT, &sa, NULL);
	sigaction(SIGHUP, &sa, NULL);

	if (draw_overlay(&target, &image, fb_id, stride, alpha) < 0) {
		rc = 3;
	} else if (once) {
		sleep_ms(900);
	} else {
		wait_for_completion(timeout);
	}

	clear_overlay(&target);

	if (mapping)
		munmap(mapping, size);
	if (fb_id)
		drmModeRmFB(target.fd, fb_id);
	if (handle) {
		struct drm_mode_destroy_dumb destroy = { .handle = handle };

		drmIoctl(target.fd, DRM_IOCTL_MODE_DESTROY_DUMB, &destroy);
	}

	free(image.rgba);
	close(target.fd);
	return rc;
}
