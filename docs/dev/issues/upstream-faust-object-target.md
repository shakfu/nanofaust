# Draft issue for grame-cncm/faust: object-code output ignores `-target`

Not filed. Edit and file at https://github.com/grame-cncm/faust/issues.

---

**Title:** `writeDSPFactoryToObjectcodeFile` ignores the target; `dynamic-faust -target ... -o foo.o` and `faust2object -llvm CPU...` emit host code

**Version:** Faust 2.95.5 and master-dev (the object writer is identical in both).

**Problem**

The [benchmark tools README](https://github.com/grame-cncm/faust/tree/master-dev/tools/benchmark#dynamic-faust) says "CPU cross-compilation can be done using the `-target` option", and `faust2object -llvm haswell core2 foo.dsp` is documented to build one object per CPU. For `.o` output, neither happens.

**Cause**

`writeDSPFactoryToObjectcodeFile(factory, path, target)` calls `crossCompile(target)`, then `writeDSPFactoryToObjectcodeFileAux`. The Aux function builds its own `TargetMachine` from the host and overwrites the module triple:

```cpp
auto TargetTriple = sys::getDefaultTargetTriple();   // compiler/generator/llvm/llvm_dynamic_dsp_aux.cpp:583
fModule->setTargetTriple(TT);
...
StringRef CPU = sys::getHostCPUName();               // :606
```

`crossCompile` changes `fTarget` and the JIT, which the Aux function does not read. So:

- `faust2object -llvm` passes `-target x86_64-apple-darwin15.6.0:$arch_cpu`, but every `NAME$cpu.o` gets the host triple and host CPU. On a Linux host they are ELF, not Mach-O.
- A `-multi` build therefore aggregates N copies of host-CPU code under different CPU names.

**Reproduction** (macOS arm64, `dynamic-faust` built from 2.95.5 `tools/benchmark/dynamic-faust.cpp` against `libfaustwithllvm.a`)

```
$ dynamic-faust -target x86_64-apple-darwin15.6.0:haswell g.dsp -o x.o && file x.o
x.o: Mach-O 64-bit object arm64
$ dynamic-faust -target x86_64-unknown-linux-gnu:haswell g.dsp -o x.o && file x.o
x.o: Mach-O 64-bit object arm64
$ dynamic-faust -target aarch64-unknown-linux-gnu:generic g.dsp -o x.o && file x.o
x.o: Mach-O 64-bit object arm64
```

The CPU is ignored too. For a non-trivial DSP (`os.osc : fi.lowpass(4, 2000)`), host-triple builds for `apple-m1`, `generic` and `cortex-a53` give byte-identical objects.

A target with no CPU (`-target x86_64-unknown-linux-gnu`) gets the host CPU appended and aborts: `LLVM ERROR: 64-bit code requested on a subtarget that doesn't support it!`.

Minor: the README synopsis puts `foo.dsp` last, but the argument loop stops at `argc-1`, so a trailing `.dsp` is never read ("file extension is not the one expected"). `faust2object` passes the `.dsp` before `-o`, which works.

**Proposed fix**

Build the `TargetMachine` from `fTarget` (via the existing `splitTarget`) when it is set, and fall back to the host only when it is empty.
