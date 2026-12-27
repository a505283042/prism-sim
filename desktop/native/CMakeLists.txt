cmake_minimum_required(VERSION 3.20)
project(aster_desktop_core C)
set(CMAKE_C_STANDARD 11)
set(_firmware_default "${CMAKE_CURRENT_LIST_DIR}/../../../PrismOS")
set(ASTER_FIRMWARE "${_firmware_default}" CACHE PATH "Explicit firmware checkout (PrismOS by default)")
option(PRISM_EXTERNAL_THEME_POC "Enable development-only external desktop layout" OFF)
option(PRISM_STORYBOOK_POC "Enable desktop-only Storybook scene" OFF)
option(PRISM_SCENE_RUNTIME "Build exact S31 async scene adapter on desktop" OFF)
if(PRISM_SCENE_RUNTIME AND (PRISM_STORYBOOK_POC OR PRISM_EXTERNAL_THEME_POC))
  message(FATAL_ERROR "Choose the unified async backend or the native reference backend, not both")
endif()
if(PRISM_STORYBOOK_POC AND NOT PRISM_EXTERNAL_THEME_POC)
  message(FATAL_ERROR "Storybook requires PRISM_EXTERNAL_THEME_POC")
endif()

get_filename_component(ASTER_FIRMWARE "${ASTER_FIRMWARE}" ABSOLUTE)
set(UI "${ASTER_FIRMWARE}/systems/zephyr/ui")
if(NOT EXISTS "${UI}/launcher/flux.c")
  message(FATAL_ERROR "Set ASTER_FIRMWARE to the firmware repository")
endif()
# PrismOS retains aster_launcher_* compatibility symbols in ui_shell.c.
# Do not compile the legacy-only launcher path against the new FLUX source.
set(PRISM_SHELL_SOURCES "")
option(PRISM_ENABLE_FAIRY_EXPERIMENT "Build local Fairy theme" OFF)
if(EXISTS "${UI}/launcher/ui_shell.c")
  list(APPEND PRISM_SHELL_SOURCES
    "${UI}/launcher/ui_shell.c"
    "${UI}/launcher/ui_shell_lifecycle.c"
    "${UI}/launcher/ui_shell_input.c"
    "${UI}/launcher/ui_shell_state.c"
    "${UI}/launcher/ui_shell_settings.c")
  if(PRISM_ENABLE_FAIRY_EXPERIMENT)
    if(NOT EXISTS "${UI}/launcher/theme_fairy.c" OR NOT EXISTS "${UI}/launcher/prism_actor_runtime.c")
      message(FATAL_ERROR "Fairy experiment requires the matching PrismOS source branch")
    endif()
    list(APPEND PRISM_SHELL_SOURCES "${UI}/launcher/theme_fairy.c" "${UI}/launcher/prism_actor_runtime.c" "${UI}/launcher/prism_scene_resource.c" "${UI}/launcher/prism_scene_view.c")
  endif()
  message(STATUS "Desktop UI: PrismOS public UI Shell")
else()
  if(PRISM_ENABLE_FAIRY_EXPERIMENT)
    message(FATAL_ERROR "Fairy experiment requires PrismOS")
  endif()
  message(STATUS "Desktop UI: legacy Aster launcher")
endif()
if(PRISM_EXTERNAL_THEME_POC)
  if(NOT EXISTS "${UI}/launcher/theme_external_poc.c" OR NOT EXISTS "${ASTER_FIRMWARE}/common/theme/prism_theme_layout.c")
    message(FATAL_ERROR "External desktop POC requires its matching PrismOS checkout")
  endif()
  list(APPEND PRISM_SHELL_SOURCES
    "${UI}/launcher/theme_external_poc.c"
    "${ASTER_FIRMWARE}/common/theme/prism_theme_layout.c")
endif()
if(PRISM_STORYBOOK_POC)
  if(NOT EXISTS "${ASTER_FIRMWARE}/common/theme/prism_theme_scene.c" OR
     NOT EXISTS "${ASTER_FIRMWARE}/common/gfx/prism_2d.c")
    message(FATAL_ERROR "Scene engine requires the matching P1.4.2d.5 firmware checkout")
  endif()
  list(APPEND PRISM_SHELL_SOURCES "${ASTER_FIRMWARE}/common/theme/prism_theme_scene.c"
    "${ASTER_FIRMWARE}/common/gfx/prism_2d.c")
endif()
if(PRISM_SCENE_RUNTIME)
  set(S31_SCENE "${UI}/launcher/theme_scene_s31.c")
  if(NOT EXISTS "${S31_SCENE}" OR NOT EXISTS "${UI}/launcher/prism_scene_host.h")
    message(FATAL_ERROR "Unified scene runtime requires matching d.12s PrismOS checkout")
  endif()
  list(APPEND PRISM_SHELL_SOURCES "${S31_SCENE}" scene_host_port.c
    "${ASTER_FIRMWARE}/common/theme/prism_theme_scene.c"
    "${ASTER_FIRMWARE}/common/theme/prism_scene_board.c"
    "${ASTER_FIRMWARE}/common/gfx/prism_2d.c"
    "${ASTER_FIRMWARE}/common/audio/aster_audio_qos.c")
  # Keep board-only audio macros off the rest of the legacy native UI.
  set_source_files_properties("${S31_SCENE}" PROPERTIES
    COMPILE_DEFINITIONS "ASTER_S31_AUDIO_QOS=1;PRISM_AUDIO_PRIORITY_LOAD=1")
  set_source_files_properties(scene_host_port.c core.c
    "${ASTER_FIRMWARE}/common/audio/aster_audio_qos.c" PROPERTIES
    COMPILE_DEFINITIONS "ASTER_S31_AUDIO_QOS=1")
endif()
include("${ASTER_FIRMWARE}/common/setup/assets.cmake")
include("${ASTER_FIRMWARE}/common/sources.cmake")
file(GLOB_RECURSE LV_SOURCES "${ASTER_FIRMWARE}/third_party/lvgl/src/*.c")
list(FILTER LV_SOURCES EXCLUDE REGEX "/(examples|tests|demos|libs)/")
list(FILTER LV_SOURCES EXCLUDE REGEX "/stdlib/(uefi|rtthread|micropython)/")
add_executable(aster-desktop-core ${ASTER_COMMON_POWER_UI} ${PRISM_SHELL_SOURCES} core.c port.c audio.c setup.c
  "${ASTER_FIRMWARE}/systems/shared/setup/setup_ui.c"
  "${ASTER_FIRMWARE}/common/setup/aster_setup_core.c"
  "${ASTER_FIRMWARE}/third_party/qrcodegen/qrcodegen.c"
  "${ASTER_FIRMWARE}/platform/esp32s3/audio_effect_engine.c"
  ${ASTER_COMMON_DEVICE_SOURCES}
  "${ASTER_FIRMWARE}/common/audio/aster_player_service.c"
  "${ASTER_FIRMWARE}/common/port/aster_os.c"
  "${ASTER_FIRMWARE}/common/port/aster_services.c"
  "${UI}/launcher/flux.c" "${UI}/launcher/flux_font.c" "${UI}/flux_draw.c"
  "${UI}/font_sd.c" "${UI}/ui_font.c" "${UI}/gesture.c" "${UI}/qpanel.c"
  "${UI}/wifi_settings.c" "${UI}/ui_splash.c"
  "${ASTER_FIRMWARE}/platform/esp32s3/touch_ui.c" "${ASTER_SYSTEM_FONT}"
  ${LV_SOURCES}
  "${ASTER_FIRMWARE}/third_party/lvgl/src/libs/bin_decoder/lv_bin_decoder.c"
  "${ASTER_FIRMWARE}/third_party/lvgl/src/libs/rle/lv_rle.c")
add_dependencies(aster-desktop-core aster_system_fonts)
target_include_directories(aster-desktop-core PRIVATE ${ASTER_COMMON_INCLUDE_DIRS} include . "${UI}" "${UI}/launcher"
  "${ASTER_FIRMWARE}/common/port" "${ASTER_FIRMWARE}/common/net"
  "${ASTER_FIRMWARE}/common/setup" "${ASTER_FIRMWARE}/third_party/qrcodegen"
  "${ASTER_FIRMWARE}/platform" "${ASTER_FIRMWARE}/platform/esp32s3"
  "${ASTER_FIRMWARE}/systems/zephyr/core" "${ASTER_FIRMWARE}/systems/zephyr/services"
  "${ASTER_FIRMWARE}/common/package" "${ASTER_FIRMWARE}/common/include"
  "${ASTER_FIRMWARE}/contract/include" "${ASTER_FIRMWARE}/third_party/lvgl" "${ASTER_FIRMWARE}/third_party/lvgl/src")
target_compile_definitions(aster-desktop-core PRIVATE
  CONFIG_ASTER_LVGL_MEM_KB=2048 CONFIG_ASTER_LAUNCHER_FLUX=1 CONFIG_ASTER_FLUX_ART_CACHE=8
  CONFIG_ASTER_AUDIO=1 CONFIG_ASTER_WIFI=1 CONFIG_ASTER_MDNS=0
  CONFIG_ASTER_AUDIO_RATE=16000 CONFIG_ASTER_AUDIO_BITS=16
  CONFIG_ASTER_FIRST_BOOT=1
  CONFIG_ASTER_DISPLAY_ROTATION=0 CONFIG_ASTER_SCREENSHOT=1
  LV_CONF_PATH="${UI}/lv_conf.h" LV_LVGL_H_INCLUDE_SIMPLE)
if(PRISM_EXTERNAL_THEME_POC)
  target_compile_definitions(aster-desktop-core PRIVATE CONFIG_PRISM_EXTERNAL_THEME_POC=1)
  target_include_directories(aster-desktop-core PRIVATE "${ASTER_FIRMWARE}/common/theme")
endif()
if(PRISM_STORYBOOK_POC)
  target_compile_definitions(aster-desktop-core PRIVATE CONFIG_PRISM_STORYBOOK_POC=1)
  target_include_directories(aster-desktop-core PRIVATE "${ASTER_FIRMWARE}/common/gfx")
endif()
if(PRISM_SCENE_RUNTIME)
  target_compile_definitions(aster-desktop-core PRIVATE
    CONFIG_PRISM_S31_SCENE_BACKEND=1 PRISM_SCENE_HOST_BACKEND=1)
  target_include_directories(aster-desktop-core PRIVATE
    "${ASTER_FIRMWARE}/common/theme" "${ASTER_FIRMWARE}/common/gfx"
    "${ASTER_FIRMWARE}/common/audio")
  if(NOT WIN32)
    find_package(Threads REQUIRED)
    target_link_libraries(aster-desktop-core PRIVATE Threads::Threads)
  endif()
endif()
if(PRISM_ENABLE_FAIRY_EXPERIMENT)
  target_compile_definitions(aster-desktop-core PRIVATE PRISM_FAIRY_EXPERIMENT=1)
endif()
include("${ASTER_FIRMWARE}/common/distribution.cmake")
aster_configure_distribution(aster-desktop-core)
if(NOT WIN32)
  target_link_libraries(aster-desktop-core PRIVATE m)
endif()


