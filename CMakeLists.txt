cmake_minimum_required(VERSION 3.15...3.31)
project(${SKBUILD_PROJECT_NAME} VERSION ${SKBUILD_PROJECT_VERSION} LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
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

find_package(Python REQUIRED COMPONENTS Interpreter Development.Module)
find_package(nanobind CONFIG REQUIRED)

nanobind_add_module(_core NB_STATIC src/nanofaust/_core.cpp)
target_include_directories(_core PRIVATE "${FAUST_PREFIX}/include")

# libfaustwithllvm.a bundles LLVM, which needs zlib and terminfo from the system.
if(APPLE)
    target_link_libraries(_core PRIVATE "${LIBFAUST}" z curses)
else()
    target_link_libraries(_core PRIVATE "${LIBFAUST}" z tinfo pthread dl)
endif()

target_compile_options(_core PRIVATE -Wall -Wextra)

install(TARGETS _core DESTINATION nanofaust)
install(DIRECTORY "${FAUST_PREFIX}/share/faust/" DESTINATION nanofaust/libraries
        FILES_MATCHING PATTERN "*.lib")
