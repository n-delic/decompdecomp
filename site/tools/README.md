# Rebuilding the KMC browser compiler

Run bash site/tools/build-kmc-wasm.sh from the repository with Docker, Python 3, Git and tar available.
The script builds the four checked-in WebAssembly modules from pinned GCC, binutils and romdev sources.
It uses Emscripten 4.0.18 and enables the worker filesystem. Ordinary site builds serve the checked-in modules directly.

Run node --test site/tools/kmc.test.mjs to check the modules. Set KMC_TOOLCHAIN to the absolute path of an installed
decompdecomp KMC GCC 2.7.2 toolchain to also compare a fixture against the native compiler.
