# Open Kung Fu Turtle firmware: build and (opt-in) flash workflow.
# Flash targets only print the esptool command unless CONFIRM=1.

FW_DIR  := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
MPY_DIR ?= $(HOME)/esp/micropython
MPYCROSS ?= $(MPY_DIR)/mpy-cross/build/mpy-cross
IDF_DIR ?= $(HOME)/esp/esp-idf
BOARD_DIR := $(FW_DIR)/boards/KUNG_FU_TURTLE
BUILD   := $(FW_DIR)/build-KUNG_FU_TURTLE
LOG     := $(BUILD).log
APP_BIN := $(BUILD)/micropython.bin
IMAGE   ?= $(FW_DIR)/build-KUNG_FU_TURTLE/micropython.bin

PORT    ?= /dev/ttyACM0
HOST    ?=
ESPTOOL := uvx --from esptool esptool --chip esp32s3 --port $(PORT)
WRITE   := $(ESPTOOL) write-flash

TABLE_ADDR := 0x8000
OTADATA_ADDR := 0x20000
SLOT1_ADDR := 0x30000
SLOT2_ADDR := 0x430000
MODEL_ADDR := 0x830000
SYS_ADDR   := 0xC30000
SLOT_SIZE  := 4194304
TABLE_CSV  := $(BOARD_DIR)/partitions-turtle.csv
TABLE_BIN  := $(BUILD)/partition-table.bin
GEN_PART   := python3 -I $(IDF_DIR)/components/partition_table/gen_esp32part.py

# Python dependencies frozen into the image, fetched at a pinned version (not committed).
DEPS := $(FW_DIR)/deps
MICRODOT_VERSION := v2.7.0
MICRODOT := $(DEPS)/microdot-$(MICRODOT_VERSION)

# The build runs from a copy of ports/esp32 under deps/ so the IDF component manager (esp-sr)
# writes its lockfile and managed_components there, not into the upstream MicroPython checkout.
# The rest of MicroPython is symlinked. Delete deps/mp to re-copy after changing MPY_DIR.
MPY_COPY := $(DEPS)/mp
PORT_DIR := $(MPY_COPY)/ports/esp32
MPY_LINKS := py extmod shared lib drivers tools mpy-cross
MPY_TAG := $(shell git -C $(MPY_DIR) describe --tags --dirty --always --match 'v[1-9].*' --abbrev=10 2>/dev/null | sed -e 's/-/@/' -e 's/-/./g' -e 's/@/-/')
MPY_HASH := $(shell git -C $(MPY_DIR) rev-parse --short HEAD 2>/dev/null)

# Speech model (built by esp-sr into the build dir) and the commit record that goes with it.
MODEL ?= $(BUILD)/srmodels/srmodels.bin
MODEL_RECORD := $(BUILD)/model-record.bin
MODEL_RECORD_ADDR := 0xC2F000

# The web app (../web) is built and frozen in when its source and node are present.
WEB_DIR := $(abspath $(FW_DIR)/../web)
ifneq ($(and $(wildcard $(WEB_DIR)/package.json),$(shell command -v node)),)
WEB_DEP := web
endif

CMOD := $(FW_DIR)/cmodules/micropython.cmake
ifneq ($(wildcard $(CMOD)),)
MP_ARGS := USER_C_MODULES=$(CMOD) FROZEN_MANIFEST=$(FW_DIR)/py/manifest.py
endif

# Print the command, or run it when CONFIRM=1.
define RUN
	@echo '$(1)'
	@if [ "$(CONFIRM)" = 1 ]; then $(1); else echo '(dry run: add CONFIRM=1 to execute)'; fi
endef

.PHONY: build deps web clean size table flash-table flash-slot1 flash-slot2 flash-model model-record boot-slot1 boot-slot2 install install-http install-model

deps: $(MICRODOT) $(PORT_DIR)

$(PORT_DIR):
	mkdir -p $(MPY_COPY)/ports
	cp -r $(MPY_DIR)/ports/esp32 $(PORT_DIR)
	rm -rf $(PORT_DIR)/build* $(PORT_DIR)/managed_components
	for d in $(MPY_LINKS); do ln -s $(MPY_DIR)/$$d $(MPY_COPY)/$$d; done

$(MICRODOT):
	git clone -q --depth 1 --branch $(MICRODOT_VERSION) https://github.com/miguelgrinberg/microdot.git $@

web:
	test -d $(WEB_DIR)/node_modules || npm ci --prefix $(WEB_DIR)
	npm run build --prefix $(WEB_DIR) && python3 -I $(FW_DIR)/scripts/freeze_web.py

build: deps $(WEB_DEP)
	@test -n "$(WEB_DEP)" || echo "web app skipped (no web/package.json or node)"
	@mkdir -p $(BUILD)
	bash -c 'export MICROPY_MPYCROSS=$(MPYCROSS) MICROPY_GIT_TAG='$(MPY_TAG)' MICROPY_GIT_HASH=$(MPY_HASH) TURTLE_PY_DIR=$(FW_DIR)/py TURTLE_MICRODOT=$(MICRODOT)/src/microdot; source $(IDF_DIR)/export.sh >/dev/null 2>&1 && \
	  make -C $(PORT_DIR) BOARD_DIR=$(BOARD_DIR) BUILD=$(BUILD) MICROPY_MPYCROSS=$(MPYCROSS) $(MP_ARGS)' > $(LOG) 2>&1 \
	  || { grep -n -i -E 'error|fail' $(LOG) | tail -20; exit 1; }
	@$(MAKE) --no-print-directory size

clean:
	rm -rf $(FW_DIR)/build-KUNG_FU_TURTLE $(FW_DIR)/build-KUNG_FU_TURTLE*.log

size:
	@test -f $(APP_BIN) || { echo "build first"; exit 1; }
	@s=$$(stat -c %s $(APP_BIN)); \
	echo "micropython.bin: $$s bytes, slot $(SLOT_SIZE) bytes, free $$(( $(SLOT_SIZE) - s ))"; \
	test $$s -le $(SLOT_SIZE)

table:
	@mkdir -p $(BUILD)
	$(GEN_PART) -q $(TABLE_CSV) $(TABLE_BIN)

# One-time layout change: table, app into slot 1, boot slot 1, and a blank littlefs
# superblock so the root filesystem is re-created at the new size (restore settings after).
flash-table: table
	@head -c 8192 /dev/zero | tr '\0' '\377' > $(BUILD)/blank8k.bin
	$(call RUN,$(WRITE) $(TABLE_ADDR) $(TABLE_BIN) $(SLOT1_ADDR) $(IMAGE) $(OTADATA_ADDR) $(FW_DIR)/otadata_slot1.bin $(SYS_ADDR) $(BUILD)/blank8k.bin)

flash-slot2:
	$(call RUN,$(WRITE) $(SLOT2_ADDR) $(IMAGE))

# The commit record (last sector of the model partition) is what lets the firmware load the model.
model-record:
	@test -f $(MODEL) || { echo "no $(MODEL): run make build, or pass MODEL=path/to/srmodels.bin"; exit 1; }
	@mkdir -p $(BUILD)
	python3 -I $(FW_DIR)/scripts/model_record.py $(MODEL) $(MODEL_RECORD)

# Speech model (srmodels.bin from the build) plus its commit record, written last, via download mode.
flash-model: model-record
	$(call RUN,$(WRITE) $(MODEL_ADDR) $(MODEL) $(MODEL_RECORD_ADDR) $(MODEL_RECORD))

flash-slot1:
	$(call RUN,$(WRITE) $(SLOT1_ADDR) $(IMAGE))

boot-slot2:
	$(call RUN,$(WRITE) $(OTADATA_ADDR) $(FW_DIR)/otadata_slot2.bin)

boot-slot1:
	$(call RUN,$(WRITE) $(OTADATA_ADDR) $(FW_DIR)/otadata_slot1.bin)

# USB update from the running firmware into the inactive slot; no download mode.
install:
	$(call RUN,python3 -I $(FW_DIR)/scripts/install_via_micropython.py $(IMAGE) --port $(PORT) --set-boot --reset)

# The same over Wi-Fi (HOST=name or address), through the web API.
install-http:
	@test -n "$(HOST)" || { echo "pass HOST=<robot name or address>"; exit 1; }
	$(call RUN,python3 -I $(FW_DIR)/scripts/install_via_http.py $(IMAGE) --host $(HOST) --set-boot --reset)

# USB update of the speech model from the running firmware; no download mode. Resets the robot.
install-model:
	@test -f $(MODEL) || { echo "no $(MODEL): run make build, or pass MODEL=path/to/srmodels.bin"; exit 1; }
	$(call RUN,python3 -I $(FW_DIR)/scripts/install_model.py $(MODEL) --port $(PORT) --reset)
