/* Minimal C host for a Faust DSP linked as an object file (see build.py). */
#include <stdio.h>
#include <stdlib.h>

#include "tremolo.h" /* generated: struct size, I/O counts, control offsets */

void allocatetremolo(char* dsp);
void destroytremolo(char* dsp);
void classInittremolo(int sample_rate);
void instanceConstantstremolo(char* dsp, int sample_rate);
void instanceCleartremolo(char* dsp);
void computetremolo(char* dsp, int count, float** inputs, float** outputs);

#define SR 48000
#define FRAMES 48

static float* control(char* dsp, int offset) { return (float*)(dsp + offset); }

int main(void) {
    char* dsp = calloc(1, TREMOLO_SIZE);
    if (!dsp) return 1;
    allocatetremolo(dsp);

    /* The init sequence of dsp::init(): class tables, constants, controls, state. */
    classInittremolo(SR);
    instanceConstantstremolo(dsp, SR);
    *control(dsp, TREMOLO_RATE_OFFSET) = TREMOLO_RATE_INIT;
    *control(dsp, TREMOLO_DEPTH_OFFSET) = TREMOLO_DEPTH_INIT;
    instanceCleartremolo(dsp);

    /* Controls can change between compute calls. */
    *control(dsp, TREMOLO_RATE_OFFSET) = 1000.0f;
    *control(dsp, TREMOLO_DEPTH_OFFSET) = 1.0f;

    float in[FRAMES], out[FRAMES];
    for (int i = 0; i < FRAMES; i++) in[i] = 1.0f;
    float* ins[TREMOLO_INPUTS] = {in};
    float* outs[TREMOLO_OUTPUTS] = {out};
    computetremolo(dsp, FRAMES, ins, outs);

    printf("tremolo: %d in, %d out, state %d bytes\n", TREMOLO_INPUTS, TREMOLO_OUTPUTS, TREMOLO_SIZE);
    for (int i = 0; i < FRAMES; i += 6) printf("out[%2d] = %.4f\n", i, out[i]);

    destroytremolo(dsp);
    free(dsp);
    return 0;
}
