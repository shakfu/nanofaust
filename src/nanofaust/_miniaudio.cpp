// miniaudio implementation, in its own file because it is slow to compile.
// The MA_NO_* options are set in CMakeLists.txt, so both files agree on struct layouts.

#define MINIAUDIO_IMPLEMENTATION
#include "miniaudio.h"
