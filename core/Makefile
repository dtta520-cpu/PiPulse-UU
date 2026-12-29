# Standalone Linux build. Only the library build needs Vulkan headers.
CC ?= cc
AR ?= ar
SDK ?= /usr
GLSL ?= $(SDK)/bin/glslangValidator
SPIRV_VAL ?= $(SDK)/bin/spirv-val
PYTHON ?= python3
CFLAGS ?= -O3 -Wall -Wextra -Werror -fstack-protector-strong
VULKAN_LIB ?= -l:libvulkan.so.1
PREFIX ?= /usr/local

SHARED := build/libpipulse_vk.so.1
STATIC := build/libpipulse_vk.a
OBJECTS := build/engine.o build/api.o
FAST := nv12 i420 mv-nv12 mv-i420 motion
PROGRAMS := $(FAST) $(addprefix wg-,$(FAST))
SPV := $(addprefix build/,$(addsuffix .spv,$(PROGRAMS)))
PUBLIC := include/pipulse_vk.h
LIBFLAGS := -std=c11 -fPIC -fvisibility=hidden -Iinclude -Ibuild -I$(SDK)/include
CLIENTFLAGS := -std=c11 -Iinclude -Lbuild -Wl,-rpath,'$$ORIGIN:$$ORIGIN/../lib'

.PHONY: all libs shaders example check check-cpu check-lifetime install dist clean
all: libs example
libs: build/libpipulse_vk.so $(STATIC)
shaders: $(SPV)
example: build/inspect build/ppvk-pipe

build:
	mkdir -p $@

$(filter build/wg-%,$(SPV)): WG := -DPP_PORTABLE=1
$(filter %i420.spv,$(SPV)): PLANAR := -DPP_I420=1
$(filter build/mv-% build/wg-mv-%,$(SPV)): SEARCH := -DPP_MOTION=1
$(filter %motion.spv,$(SPV)): shaders/motion.comp
$(filter-out %motion.spv,$(SPV)): shaders/nv12.comp
$(SPV): Makefile | build
	$(GLSL) -V $(SEARCH) $(PLANAR) $(WG) --target-env vulkan1.1 -o $@.new $(filter %.comp,$^)
	$(SPIRV_VAL) --target-env vulkan1.1 $@.new
	mv $@.new $@

build/shaders.h: tools/embed.py $(SPV)
	$(PYTHON) -I $< $(SPV) >$@.new
	mv $@.new $@

build/engine.o: src/convert.inc
build/api.o: build/shaders.h
$(OBJECTS): build/%.o: src/%.c $(PUBLIC) src/engine.h Makefile | build
	$(CC) $(CPPFLAGS) $(CFLAGS) $(LIBFLAGS) -c $< -o $@.new
	mv $@.new $@
$(STATIC): $(OBJECTS)
	$(AR) rcs $@.new $^
	mv $@.new $@
$(SHARED): $(OBJECTS)
	$(CC) $(LDFLAGS) -shared -Wl,-soname,$(@F),-z,defs,-z,relro,-z,now -o $@.new $^ $(VULKAN_LIB)
	mv $@.new $@
build/libpipulse_vk.so: $(SHARED)
	ln -sfn $(<F) $@
build/inspect: examples/inspect.c
build/ppvk-pipe: examples/pipe.c
build/inspect build/ppvk-pipe: $(PUBLIC) build/libpipulse_vk.so Makefile | build
	$(CC) $(CPPFLAGS) $(CFLAGS) $(CLIENTFLAGS) $(LDFLAGS) -o $@.new $(filter %.c,$^) -lpipulse_vk
	mv $@.new $@

check: all
	build/inspect
	$(PYTHON) -I tests/test_frames.py
check-cpu: all
	build/inspect --cpu
	$(PYTHON) -I tests/test_frames.py --cpu
build/test-lifetime: tests/test_lifetime.c $(PUBLIC) $(STATIC) Makefile
	$(CC) $(CPPFLAGS) $(CFLAGS) -std=c11 -UNDEBUG -Iinclude -I$(SDK)/include \
	    $(LDFLAGS) -Wl,--wrap=malloc,--wrap=calloc,--wrap=free,--wrap=vkWaitForFences \
	    -o $@.new $< $(STATIC) $(VULKAN_LIB)
	mv $@.new $@
check-lifetime: build/test-lifetime
	build/test-lifetime

install: libs
	install -d "$(DESTDIR)$(PREFIX)/include" "$(DESTDIR)$(PREFIX)/lib/pkgconfig"
	install -m 644 $(PUBLIC) "$(DESTDIR)$(PREFIX)/include/"
	install -m 644 $(STATIC) "$(DESTDIR)$(PREFIX)/lib/"
	install -m 755 $(SHARED) "$(DESTDIR)$(PREFIX)/lib/"
	ln -sfn $(notdir $(SHARED)) "$(DESTDIR)$(PREFIX)/lib/libpipulse_vk.so"
	install -m 644 pipulse-vk.pc "$(DESTDIR)$(PREFIX)/lib/pkgconfig/"

dist: all
	$(PYTHON) -I tools/dist.py "$$($(CC) -dumpmachine)"

clean:
	rm -rf build
