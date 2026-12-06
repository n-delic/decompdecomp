from pathlib import Path
from types import SimpleNamespace

from decompnet.app import donor_build, donor_sources


def _make_project(tmp_path: Path, makefile: str):
    (tmp_path / 'Makefile').write_text(makefile)
    return SimpleNamespace(root=tmp_path)


def test_donor_build_recognises_ido_recomp_tarball_and_version_pattern_overrides(tmp_path):
    fp = _make_project(tmp_path, """
VERSION ?= us.v10
RECOMP_FILE := ido-5.3-recomp-macos.tar.gz
RECOMP_DIR := tools/ido-recomp/macos
RECOMP_CC := $(RECOMP_DIR)/cc
CC := $(RECOMP_CC)
OPT_FLAGS := -O2
MIPSBIT := -mips2
CFLAGS := -c -Wab,-r4300_mul -non_shared -G 0 -Xcpluscomm $(OPT_FLAGS) $(MIPSBIT) -D_FINALROM
build/$(VERSION)/src/core1/ultra/audio/%.c.o: OPT_FLAGS = -O3
""")
    settings = donor_build.Settings(fp)
    core2 = SimpleNamespace(
        source='src/core2/code_D9B0.c',
        base=tmp_path / 'build/us.v10/src/core2/code_D9B0.c.o',
        scratch=None,
    )
    profile = settings.for_unit(core2)
    assert profile is not None
    assert profile['toolchain'] == 'ido-5.3'
    assert '-O2' in profile['flags']
    assert '-mips2' in profile['flags']
    assert '-D_FINALROM' in profile['flags']

    audio = SimpleNamespace(
        source='src/core1/ultra/audio/seq.c',
        base=tmp_path / 'build/us.v10/src/core1/ultra/audio/seq.c.o',
        scratch=None,
    )
    audio_profile = settings.for_unit(audio)
    assert audio_profile is not None
    assert audio_profile['toolchain'] == 'ido-5.3'
    assert '-O3' in audio_profile['flags']


def test_donor_reader_flatten_deduplicates_guarded_headers_but_not_unguarded(tmp_path):
    inc = tmp_path / 'include'
    inc.mkdir()
    big_enum = 'enum E {\n' + '\n'.join(f'    E_{i} = {i},' for i in range(5000)) + '\n};\n'
    (inc / 'enums.h').write_text('#ifndef ENUMS_H\n#define ENUMS_H\n' + big_enum + '#endif\n')
    (inc / 'a.h').write_text('#pragma once\n#include "enums.h"\nint a_fn(void);\n')
    (inc / 'b.h').write_text('#include "enums.h"\n#include "a.h"\nint b_fn(void);\n')
    (inc / 'xmacro.inc').write_text('X(1)\n')
    src = tmp_path / 'unit.c'
    src.write_text('#include "a.h"\n#include "b.h"\n#include "enums.h"\n#include "xmacro.inc"\n#include "xmacro.inc"\n')

    reader = donor_sources.DonorReader({'root': str(tmp_path), 'include_roots': str(inc)})
    flat = reader.flatten(src)
    assert flat.count('enum E {') == 1
    assert flat.count('int a_fn(void);') == 1
    assert flat.count('X(1)') == 2
