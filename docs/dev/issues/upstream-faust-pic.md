# Draft issue for grame-cncm/faust: LLVM backend emits non-PIC objects on Linux

Not filed. Edit and file at https://github.com/grame-cncm/faust/issues.

---

**Title:** LLVM backend: object and machine code are not position-independent on ELF targets

**Version:** Faust 2.95.5, LLVM 23.1.3 (prebuilt `libfaustwithllvm.a`). The object writer is unchanged on master-dev.

**Problem**

On x86-64 Linux, objects from `writeDSPFactoryToObjectcodeFile` cannot be linked into a PIE executable or a shared library:

```
ld: tremolo.o: relocation R_X86_64_32S against `.bss' can not be used when making a PIE object; recompile with -fPIE
```

`dynamic-faust -o foo.o` (`tools/benchmark/dynamic-faust.cpp:185`) calls the same function, so command-line users hit this too. `faust2object -llvm` goes through `dynamic-faust`, so it is affected on Linux hosts as well. Its hard-coded Darwin `-target` does not help, because the object writer ignores `-target` (see upstream-faust-object-target.md).

Most Linux toolchains build PIE by default, so a plain `cc host.c tremolo.o` fails. `-no-pie` works for executables. There is no workaround for shared libraries or plugins short of recompiling the bitcode.

**Cause**

Neither native-code path sets a relocation model, so LLVM uses the target default. For ELF the default is static.

- `writeDSPFactoryToObjectcodeFileAux` (`compiler/generator/llvm/llvm_dynamic_dsp_aux.cpp`) passes an empty `optional<Reloc::Model>()` to `createTargetMachine`.
- `initJIT` (same file) never calls `EngineBuilder::setRelocationModel`. The JIT's cached object, returned by `writeDSPFactoryToMachine`, uses the same default.

**Proposed fix**

```cpp
auto RM = optional<Reloc::Model>(Reloc::PIC_);   // writeDSPFactoryToObjectcodeFileAux
builder.setRelocationModel(Reloc::PIC_);         // initJIT
```

Darwin and Win64 already default to PIC, so this changes only ELF output. PIC on x86-64 and aarch64 uses PC-relative addressing, so the runtime cost should be small. Unmeasured.

An opt-in compile option (e.g. `-fpic`) is the alternative, if the default must stay unchanged.
