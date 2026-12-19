cmake_minimum_required(VERSION 3.15...3.31)
project(${SKBUILD_PROJECT_NAME} VERSION ${SKBUILD_PROJECT_VERSION} LANGUAGES C CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

if(WIN32)
    message(FATAL_ERROR "nanofaust: the prebuilt libfaustwithllvm.lib is not MSVC ABI compatible")
endif()

# Populated by scripts/setup_faust.py
set(FAUST_PREFIX "${CMAKE_CURRENT_SOURCE_DIR}/thirdparty/faust" CACHE PATH "Faust install prefix")
set(LIBFAUST "${FAUST_PREFIX}/lib/libfaustwithllvm.a")
if(NOT EXISTS "${LIBFAUST}")
    message(FATAL_ERROR "nanofaust: ${LIBFAUST} not found; run: python3 scripts/setup_faust.py")
endif()

# libsamplerate 0.2.2, for soundfiles at the DSP rate and nanofaust.resample.
set(LSR "${CMAKE_CURRENT_SOURCE_DIR}/thirdparty/libsamplerate")
add_library(samplerate STATIC "${LSR}/src/samplerate.c" "${LSR}/src/src_sinc.c"
    "${LSR}/src/src_linear.c" "${LSR}/src/src_zoh.c")
target_include_directories(samplerate PUBLIC "${LSR}/include")
target_compile_definitions(samplerate PRIVATE PACKAGE="libsamplerate" VERSION="0.2.2"
    HAVE_STDBOOL_H=1 HAVE_VISIBILITY=1
    ENABLE_SINC_FAST_CONVERTER ENABLE_SINC_MEDIUM_CONVERTER ENABLE_SINC_BEST_CONVERTER)
set_target_properties(samplerate PROPERTIES POSITION_INDEPENDENT_CODE ON C_VISIBILITY_PRESET hidden)

# SKBUILD_SABI_COMPONENT is Development.SABIModule when wheel.py-api requests abi3.
find_package(Python REQUIRED COMPONENTS Interpreter Development.Module ${SKBUILD_SABI_COMPONENT})
find_package(nanobind CONFIG REQUIRED)

# STABLE_ABI: one abi3 wheel for 3.12+; nanobind skips it before 3.12 and on free-threaded builds.
# FREE_THREADED: all libfaust calls and Dsp state are locked (see _core.cpp).
nanobind_add_module(_core NB_STATIC STABLE_ABI FREE_THREADED
    src/nanofaust/_core.cpp src/nanofaust/_midi.cpp src/nanofaust/_miniaudio.cpp)
target_include_directories(_core SYSTEM PRIVATE "${FAUST_PREFIX}/include"
    "${CMAKE_CURRENT_SOURCE_DIR}/thirdparty/miniaudio"
    "${CMAKE_CURRENT_SOURCE_DIR}/thirdparty/libremidi/include")
# Device I/O, decoding, and encoding only. miniaudio loads the OS audio libraries at run time, so none are linked.
target_compile_definitions(_core PRIVATE MA_NO_GENERATION
    MA_NO_RESOURCE_MANAGER MA_NO_NODE_GRAPH MA_NO_ENGINE)

# libfaustwithllvm.a bundles LLVM, which needs zlib and terminfo from the system.
if(APPLE)
    target_link_libraries(_core PRIVATE "${LIBFAUST}" z curses)
else()
    target_link_libraries(_core PRIVATE "${LIBFAUST}" z tinfo pthread dl)
endif()

target_compile_definitions(_core PRIVATE LIBREMIDI_HEADER_ONLY LIBREMIDI_NO_BOOST)
if(APPLE)
    target_compile_definitions(_core PRIVATE LIBREMIDI_COREMIDI)
    target_link_libraries(_core PRIVATE "-framework CoreMIDI" "-framework CoreAudio"
        "-framework CoreFoundation")
else()
    # Headers only: libremidi loads libasound at run time, so it is not linked here.
    find_package(ALSA REQUIRED)
    target_compile_definitions(_core PRIVATE LIBREMIDI_ALSA)
    target_include_directories(_core SYSTEM PRIVATE "${ALSA_INCLUDE_DIRS}")
endif()

target_link_libraries(_core PRIVATE samplerate)
target_compile_options(_core PRIVATE -Wall -Wextra)

install(TARGETS _core DESTINATION nanofaust)
