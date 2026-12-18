# Wrapper that pulls the pinned espressif/esp-sr (see idf_component.yml) into the build
# and re-exports its headers to the MicroPython component.
idf_component_register(REQUIRES espressif__esp-sr)
