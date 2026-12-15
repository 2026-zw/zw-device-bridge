set(json_component)
if(IDF_VERSION_MAJOR LESS 6)
    set(json_component json)
endif()
set(bridge_sources "zw_device_bridge.c")
if(CONFIG_ZW_BRIDGE_DEVICE_ADAPTER)
    list(APPEND bridge_sources "zw_bridge_device.cc")
endif()
idf_component_register(SRCS ${bridge_sources}
    INCLUDE_DIRS "include"
    REQUIRES ${json_component}
    PRIV_REQUIRES esp_driver_usb_serial_jtag esp_app_format esp_hw_support esp_system esp_timer heap)
