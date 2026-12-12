# Native MIPSpro 7.2.1 C++ frontend

On Apple Silicon, decompdecomp's project builds use a local `edgcpfe-native` when the project uses the
`tools/ncc721.sh` and `tools/fetch-mipspro721.sh` layout and its original frontend has the expected checksum.
The existing driver still passes the same flags and uses the same IDO 7.1 backend. If the native frontend
fails or omits its Ucode or symbol table, decompdecomp retries with the project's QEMU command.
Set `MIPSPRO721_FORCE_QEMU=1` in the app's environment to use QEMU throughout the build.

To build the companion locally, start with a recursive checkout of decompals/ido-static-recomp at
`e413af17ebc40fae540b80e3fbdb89e41bbc66f0` and apply [ido-mipspro721.patch](ido-mipspro721.patch) there.
Set `frontend` to the absolute path to your own original `edgcpfe` from the MIPSpro 7.2.1 tool.
Check its SHA-256 with `shasum -a 256`. The expected digest is
`459cc16e72de63fb17137cd7dc02f4bc211044e40e0956a92e81eeda47e1d9a3`.

From the patched recompiler checkout, run these commands with the Apple Silicon command-line tools and GNU Make.

```sh
gmake setup RELEASE=1
build/recomp.elf "$frontend" > build/edgcpfe-721.c
clang -std=c11 -Os -fno-strict-aliasing -I. -c build/edgcpfe-721.c -o build/edgcpfe-721.o
clang -std=c11 -Os -fno-strict-aliasing -I. -DIDO72 -Wno-deprecated-declarations \
    -c libc_impl.c -o build/libc-721.o
gmake build/7.1/version_info.o RELEASE=1
clang -o build/edgcpfe-native build/edgcpfe-721.o build/libc-721.o build/7.1/version_info.o -lm
destination="$HOME/Library/Application Support/decompnet/native-companions/mipspro-7.2.1"
mkdir -p "$destination"
install -m 755 build/edgcpfe-native "$destination/edgcpfe-native"
```
