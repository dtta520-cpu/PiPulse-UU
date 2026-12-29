# Raspberry Pi 5 / Debian 13 arm64. The build never edits the UU service.
CC ?= cc
SDK ?= /usr
GLSL ?= $(SDK)/bin/glslangValidator
SPIRV_VAL ?= $(SDK)/bin/spirv-val
PYTHON ?= /usr/bin/python3
MV_BUILD ?= $(CURDIR)/build/motion

CFLAGS ?= -O3 -mcpu=cortex-a76 -Wall -Wextra -Werror -fPIC -fstack-protector-strong -D_FORTIFY_SOURCE=2
SOFLAGS := -shared -Wl,-z,defs,-z,relro,-z,now
RPATH := -Lbin -Wl,-rpath,'$$ORIGIN'
X11_LIBS := -lX11 -lXext -l:libXdamage.so.1 -l:libXfixes.so.3
BASE := native/uu_common.h native/uu_idle.h
VIDEO := bin/capture.so bin/v3d.so
MOTION := native/motion.h bin/capture-mv.so bin/v3d-mv.so
MOTION_LIBS := -Wl,--exclude-libs,ALL $(RPATH) -l:capture-mv.so -l:v3d-mv.so -l:libyuv.so.0 -lpthread -lm -ldl
SHADERS := bin/nv12.spv bin/i420.spv bin/mv-nv12.spv bin/mv-i420.spv bin/motion.spv
CORE_LIB := core/build/libpipulse_vk.a
CORE_PROGRAMS := $(patsubst bin/%,core/build/%,$(SHADERS))

.PHONY: all prepare compat motion motion-link shaders test gpu-test check doctor dist
.PHONY: core core-programs core-test core-test-cpu uu-test-cpu
all: compat motion

# Only local files are prepared here. Selection of a service mode is explicit.
prepare:
	$(PYTHON) -I uu-pi prepare

doctor:
	$(PYTHON) -I tools/doctor.py

# Run after the desired source revision and its arm64 build have been tested.
dist:
	$(PYTHON) -I tools/release.py

bin:
	mkdir -p bin

# The standalone build owns the engine and all shader variants. The
# adapter links only the engine object from the archive, keeping the
# existing local shader bundle ABI and deployment layout.
core-programs:
	$(MAKE) -C core $(patsubst core/%,%,$(CORE_PROGRAMS))
core: core-programs
	$(MAKE) -C core all
core-test: core
	$(MAKE) -C core check
core-test-cpu: core
	$(MAKE) -C core check-cpu
uu-test-cpu: core shaders
	$(PYTHON) -I tests/uu_core_cpu.py
$(CORE_PROGRAMS): core-programs
	@test -f $@
$(CORE_LIB): core
	@test -f $@
shaders: $(SHADERS)
$(SHADERS): bin/%.spv: core/build/%.spv | bin
	cp $< $@.new
	mv $@.new $@

bin/v3d-mv.so bin/capture-mv.so: MV = -DPP_MOTION
bin/v3d.so bin/v3d-mv.so: native/uu_vulkan.c $(CORE_LIB) | bin
	$(CC) $(CPPFLAGS) $(CFLAGS) $(MV) -Icore/include -Icore/src $(SOFLAGS) $(LDFLAGS) -o $@.new $< $(CORE_LIB) -l:libvulkan.so.1
	mv $@.new $@
bin/capture-mv.so: XCB_LIBS = -l:libX11-xcb.so.1 -lxcb -l:libxcb-shm.so.0
bin/capture.so bin/capture-mv.so: native/capture.c native/motion_shm.h | bin
	$(CC) $(CPPFLAGS) $(CFLAGS) $(MV) $(SOFLAGS) $(LDFLAGS) -o $@.new $< $(X11_LIBS) $(XCB_LIBS)
	mv $@.new $@

compat: prepare bin/nv12.spv bin/i420.spv bin/uu.so bin/hevc.so
bin/uu.so: native/uu.c native/uu_skip.h $(BASE) $(VIDEO)
	$(CC) $(CPPFLAGS) $(CFLAGS) -I$(SDK)/include $(SOFLAGS) $(LDFLAGS) -o $@.new $< $(RPATH) -l:capture.so -l:v3d.so -l:libx264.so.164 -l:libyuv.so.0
	mv $@.new $@
bin/hevc.so: native/hevc.c native/hevc_repeat.h native/hevc_repeat_data.h $(BASE) $(VIDEO)
	$(CC) $(CPPFLAGS) $(CFLAGS) -I$(SDK)/include $(SOFLAGS) $(LDFLAGS) -o $@.new $< $(RPATH) -l:capture.so -l:v3d.so -l:libx265.so.215 -l:libyuv.so.0
	mv $@.new $@

motion: prepare bin/motion.spv bin/mv-nv12.spv bin/mv-i420.spv bin/capture-mv.so bin/v3d-mv.so
	sh native/motion/build.sh "$(MV_BUILD)"
	$(MAKE) motion-link
motion-link: bin/motion264.so bin/motion265.so
bin/motion264.so: native/uu.c native/uu_skip.h $(BASE) $(MOTION) $(MV_BUILD)/264/libx264.a
	$(CC) $(CPPFLAGS) $(CFLAGS) -D_GNU_SOURCE -DPP_MOTION -I$(MV_BUILD)/264 -I$(MV_BUILD)/x264 $(SOFLAGS) $(LDFLAGS) -o $@.new $< $(MV_BUILD)/264/libx264.a $(MOTION_LIBS)
	mv $@.new $@
bin/motion265.so: native/hevc.c native/hevc_repeat.h native/hevc_motion_data.h $(BASE) $(MOTION) $(MV_BUILD)/265/libx265.a
	$(CC) $(CPPFLAGS) $(CFLAGS) -D_GNU_SOURCE -DPP_MOTION -I$(MV_BUILD)/265 -I$(MV_BUILD)/x265/source $(SOFLAGS) $(LDFLAGS) -o $@.new $< $(MV_BUILD)/265/libx265.a $(MOTION_LIBS) -lstdc++ -lrt
	mv $@.new $@

test:
	PIPULSE_V3D_TEST=0 $(PYTHON) -m unittest discover -s tests -v
check:
	./uu-pi check
gpu-test: check
	PIPULSE_V3D_TEST=1 $(PYTHON) -m unittest discover -s tests -v
