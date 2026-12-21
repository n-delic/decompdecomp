"""Exact SDK library entries from a known linked N64 image.

The bodies refer to linked functions and constants. Bind the full body digest
to the analysis image digest so identical instructions cannot identify a
different image's implementation. Store only digests, sizes and names.
"""
import hashlib

CORPUS = 'N64 C runtime'
_LINKED_IMAGE = 'd347159808f0374a93cf44cfb6135d8f56279f7b'
_LINKED_CLEANUP_THREE_WORDS = '1824380911579424e50042d45aef4851f7ab25a7'
_LINKED_CLEANUP_SLOT = 'eb9bacb12eb6665be9936a3e1dfd6d57b2eaabdb'
_KNOWN = {
    _LINKED_IMAGE: {
        'dd2ba42627dae6bc53ff6e61ca8ca0cfbe7f38149db59f304e22c4f9b5fa0897': ('atan2', 364),
        '8991c66219b057ccddd77b017db7eacf6b2569fd0c1338390313ddbe3024045d': ('log', 232),
        '3800217312c49d1fa8ff5c34782d0481830d3dc9aa4f08236d2dd7b5012b3078': ('sin', 224),
        'e559352b58aed460f5708a4a0e519d8e7ad7a9c15a5c7b22d23ea09472620fd5': ('cos', 152),
        'edc8f9769d484b63cae532ab0740bfb1817d9c294d9d25a5754c8bb7f2462f9b': ('tan', 212),
        'fb814f8e0cb680506fb611e3b96340cb2a085c70e8749a4cc314aef5e114ed5f': ('sqrt', 540),
        'd1b8e02bfd5e2c5514fe5b58ba1aca3f52fde2cd6e4e6a66f2721176b394ddd9': ('strcpy', 200),
        '82b5982445b3366b275d92e0bc0370cd7122c0ecf804a7658c906ab1ddb31594': ('strupr', 96),
    },
    # libgcc2.c's __udivmoddi4 (GCC 2.7.2) with longlong.h's count_leading_zeros table (__clz_tab, 0,1,2,2,3,3,3,3,4...)
    # and its MIPS umul_ppmm asm. Told by its callers: __divdi3, __udivdi3 and __umoddi3 of this image match the libgcc2
    # sources and call it as (u, v, &remainder); the divide-by-zero `break 7` and the two-word udiv_qrnnd_c steps agree.
    # Only this image's copy is listed: the image digest binds the body to it.
    'ed0fe7c9a2e8015bdf8262d35065f53c6fcea60f': {
        '4bee29095ef2f2997a0e010696463aaba82d3bb7c2f4ecd64cebede00dc2a16a': ('__udivmoddi4', 1596),
    },
    # A second linked build matches all 399 instructions of the entry above:
    # nine internal jumps have the same relative targets, and three pairs of
    # instructions address a different copy of the identical 256-byte clz table.
    'ab07cb04009dc3d986be1a3e6788610afa6148f9': {
        '60dc6824fb66c1585b13f58d6368f935695e171b2d3e35bc0d4ae73eddea0266': ('__udivmoddi4', 1596),
    },
    # Two more linked builds match the same 399 instructions: only nine
    # internal jump addresses and three pairs of clz-table addresses differ.
    # Each referenced 256-byte table matches the known build byte for byte.
    '70d08c55952d61fdb1e52a04836bd75b5bc2a428': {
        'b5d6c40b2bf131801c76b7b79742c00e889d4a75d2421e4170b0f9347b1c4015': ('__udivmoddi4', 1596),
    },
    'd2fb7f03a895a0c2c61de58c63af9b2db2439c75': {
        'e84a336c930ad662e6d7934775bf971486654b8051a1c107e9f0aaf5aa3e99a8': ('__udivmoddi4', 1596),
    },
    # Another linked build agrees with both the first and the SN builds across all 399 words:
    # nine internal jumps keep their relative destinations, and three address pairs resolve
    # to the same 256-byte clz table as in the known builds.
    '697c1e895fc840826fcb6a6f37411a2af6d6f47c': {
        '580f39f841f6ccea3e50bed12168ca82ae577a0864bd0307f200de25c4ed8ffb': ('__udivmoddi4', 1596),
    },
    # An N64 racing game's SN GCC 2.7.2 build (0001, -O2): rebuilt from libgcc2.c's __udivmoddi4 with SN cc1n64 and
    # asn64, all 399 words agree apart from the unlinked jumps and clz-table addresses, and the referenced 256-byte
    # table is the known one. Its umul_ppmm is a multu/mflo/mfhi asm (mflo before mfhi), which no C reproduces, so
    # agents spent 240 compiles on it as C (best 4465) before it was found.
    '9672fa010a06adf01074c9720ee46031f5d9e101': {
        'e02ecfdc362762324920395e3509c153a943d4ad265a6b57028051ebaea8cb34': ('__udivmoddi4', 1596),
    },
    # An N64 shooter's SN GCC 2.7.2 build (0001, -O2): compared word by word with the SN 0001 -O2 build above, the
    # other builds and the 2.7.2 sources. All 399 words agree apart from nine internal jump targets and three pairs
    # of instructions that address the clz table; the 256-byte table it references (0, 1, 2, 2, 3 x4, ... 8 x128)
    # is the known one. Its umul_ppmm is the multu/mflo/mfhi asm, which no C reproduces.
    '7c670b224acfa960df902c866febb679806cb3fb': {
        '03337f41ec00bd0832b2737f23cedb8b6d86db30758e4a3363d1d47204cf3e4c': ('__udivmoddi4', 1596),
    },
    # libgcc2.c's __umoddi3 and __divdi3 as SN GCC 2.8.1 built them, with __udivmoddi4 inlined and each body's own
    # reference to a clz table. Told by their only callers, libultra's own C: _Litob indexes its digit table with the
    # `%` of an unsigned long long through the first, and lldiv's quotient is the `/` of two long longs through the
    # second (it then multiplies back for the remainder). The bodies follow libgcc2's udiv_qrnnd_c steps; they refer
    # to linked addresses, so only this image's copies are listed.
    '329f4d560b0ba7da622edd9b84523e86e265fffe': {
        'c7aef2cbbfa32126c10f8cd6163fc19354ae5ac61f6b7aeb8bf5c8c773a3d290': ('__umoddi3', 1268),
        '0725799e5dedf7255d099304853ea4690453c16a0f37ff5a9c87f2c7f16c370a': ('__divdi3', 1516),
    },
}
# The PI manager references the EPI DMA entry. The scheduler uses linked
# addresses for queues and OS globals when saving and restoring context.
_LIBULTRA = {
    # Four helpers match the 2.0I llcvt object byte for byte. The two unsigned
    # conversions differ only at the linked constant addresses; both constants match.
    '6da1a6a2bda687d50e798d80c342948ad1738202': {
        '48aaeb35564e08822c2bdb27216388c251c5694800d6ecdfcf7e097b9a755ac0':
            ('__d_to_ll', 28, True, 'libc/llcvt.c'),
        'f8bea959cb8ea987ad5d91b842cf546fb7d18ff8fc740c2e8417d4270aad84cd':
            ('__f_to_ll', 28, True, 'libc/llcvt.c'),
        'dcff610b8bf0a19cae292358d4dc3be7813ca66df72ab3e63e365fbd2665a814':
            ('__d_to_ull', 160, True, 'libc/llcvt.c'),
        '00dc74dfb22b0b1c45e63f0c92c27b961bc5b9e4dd13d1714fefb39495e8ce0e':
            ('__f_to_ull', 156, True, 'libc/llcvt.c'),
        '3ba11f1a28a9802b21e5d730228be65dacb4301cb4c994f6806afc96828168e9':
            ('__ll_to_d', 24, True, 'libc/llcvt.c'),
        '2982a1e508fc621881ff0dd7f87fbd3b7c4887c2e03cfb32508c90fe86bb5fe5':
            ('__ll_to_f', 24, True, 'libc/llcvt.c'),
    },
    # Six consecutive conversion helpers were compared instruction by instruction with the pinned
    # libultra 2.0I build of libc/llcvt.c. Four bodies are identical; the two unsigned conversions
    # differ only in their linked constant addresses, and both eight-byte constants also match.
    # Bind these short or relocated bodies to the complete original and expanded analysis images.
    'cf806ff2603640a748fca5026ded28802f1f4a50': {
        '48aaeb35564e08822c2bdb27216388c251c5694800d6ecdfcf7e097b9a755ac0':
            ('__d_to_ll', 28, True, 'libc/llcvt.c'),
        'f8bea959cb8ea987ad5d91b842cf546fb7d18ff8fc740c2e8417d4270aad84cd':
            ('__f_to_ll', 28, True, 'libc/llcvt.c'),
        'f827e7595e739486bed493f6652a7f4f147490ddcb4bf2134eaa2711cbaa426a':
            ('__d_to_ull', 160, True, 'libc/llcvt.c'),
        'c026001547b5a50c4149ac721e28d292d23ba56d3986c458544b586143391b6c':
            ('__f_to_ull', 156, True, 'libc/llcvt.c'),
        '3ba11f1a28a9802b21e5d730228be65dacb4301cb4c994f6806afc96828168e9':
            ('__ll_to_d', 24, True, 'libc/llcvt.c'),
        '2982a1e508fc621881ff0dd7f87fbd3b7c4887c2e03cfb32508c90fe86bb5fe5':
            ('__ll_to_f', 24, True, 'libc/llcvt.c'),
    },
    # Complete linked bytes from an image whose public symbol map identifies these entries.
    # The interrupt routines were compared instruction by instruction with a verified SDK build:
    # only the linked addresses of the same globals and interrupt-mask table differ. The table's
    # 128 bytes match; the preamble was assembled from the SDK source and linked at its target.
    '47ae795a2b12783a13e2b8d03439ce9a39fc826c': {
        '8081d37a7463efd172c8f0b006ee7ce4fddb12826faab65073fafe16ce990dab':
            ('__osExceptionPreamble', 16, False, 'os/exceptasm.s'),
        # Both exception entries match a second SDK build instruction by
        # instruction after resolving their linked addresses; their 32-byte cause table matches.
        'ffd9b4ef7ede2edbbad8f193da4f14f841318f70e870c0e4e54b992273702a1f':
            ('__ptExceptionPreamble', 32, False, 'os/exceptasm.s'),
        'bbf04453bd2414ee9dfe1663dd5f74f625126b8d485f2995bc644b438a8f6a71':
            ('__ptException', 160, False, 'os/exceptasm.s'),
        '54687027e918662c0f4fad3b0c02369bcb54450afefab18763aeb2a130f15c15':
            ('__osDisableInt', 112, False, 'os/interrupt.s'),
        '56d0980fd0dbff05336c1bf6863ee9d7df5b5e914ed6bfa1e67cbb51531cc0d6':
            ('osSetIntMask', 160, False, 'os/setintmask.s'),
    },
    _LINKED_CLEANUP_THREE_WORDS: {
        'cb6887bd3a5941c6251ff092561b66d2fa53929becbf2cc8f3715e0972ec68fa':
            ('__osDispatchThread', 380, False, 'os/exceptasm.s'),
        '3b278142e6244777038334c3fe9182c3e6d5d528be3334528be8053492c444d0':
            ('__osCleanupThread', 12, False, 'os/exceptasm.s'),
    },
    _LINKED_CLEANUP_SLOT: {
        '49204e7bcbcbb5aa09f6bd05cc18cce5b6a108c1fad5dd19cdacafc43298981a':
            ('__osDispatchThread', 380, False, 'os/exceptasm.s'),
        '0a995ca509a00083c2fedae1bb36d2e75c8fbd76e8fe38802abe620e4bd0f343':
            ('__osCleanupThread', 8, False, 'os/exceptasm.s'),
    },
    '70d08c55952d61fdb1e52a04836bd75b5bc2a428': {
        'f5183d7de6c4f9af7e9cbef377ed73e3777aded4aca8c731517b942ae3b0eb22':
            ('__osDispatchThread', 380, False, 'os/exceptasm.s'),
        '7293df9a83f05c62098c262ee68f059973d64519cae0ca9dd53cef242eeb8ff9':
            ('__osCleanupThread', 12, False, 'os/exceptasm.s'),
    },
    'd2fb7f03a895a0c2c61de58c63af9b2db2439c75': {
        '05a713617290f417c521b3ad4a4fe7e1761e262782152541310369bda7666e4a':
            ('__osDispatchThread', 380, False, 'os/exceptasm.s'),
        'eab6c45cb505ba249cd0c3b8d90e65e1f92aef7b49df5deba3d7bde755739565':
            ('__osCleanupThread', 12, False, 'os/exceptasm.s'),
    },
    _LINKED_IMAGE: {
        '6df5833b52a06e452920791e169336c96b19c5fb45c111dca9b4950e844bb6bf':
            ('__osEPiRawStartDma', 492, True, 'io/epirawdma.c'),
        'ee9739c6cc43722de7448204888a8dc83abb0b4baf964a89484edb55932d2453':
            ('__osEnqueueAndYield', 264, False, 'os/exceptasm.s'),
        # Timer, initialization, and scheduler callers corroborate the
        # names of the register accessors, which have very short bodies.
        'da3f6c89552e0ed52b5872b8398bbc13755c0deaa60d29d429fa7f4707694df2':
            ('__osDisableInt', 112, False, 'os/interrupt.s'),
        'b6f58a0412d63a52440645623c5a49320459a39befc7ea4359a374051eceb105':
            ('__osRestoreInt', 28, False, 'os/interrupt.s'),
        '974544a72c7c790c5bf1d0ac8efb349bc7c0a15650913c5f22f6c5ebefff225f':
            ('__osGetCause', 12, False, 'os/getcause.s'),
        '923a8ad5844532bc55f28624d13567c9795c3f893ebf07353f29b4ea1df8bc84':
            ('osGetCount', 12, False, 'os/getcount.s'),
        '2ea7fc1f266eee7e59be3d8ffee2aebda5c74a4e6765e268c725a9a6a9f50ddf':
            ('__osGetSR', 12, False, 'os/getsr.s'),
        '36d5b735ab25f9bb478700d6bf34d5e54555d915b3f13a889e07eade088947cd':
            ('__osSetCompare', 12, False, 'os/setcompare.s'),
        '8c9798aafb630c54a679991a2a686c3379687a94f8b3c8c14e5eafe1cd8cb961':
            ('__osSetSR', 16, False, 'os/setsr.s'),
        '57a60924b5ab6bcac4231c2f07f0716ee5d63495724303dbfa626ca0f4112708':
            ('__osSetWatchLo', 16, False, 'os/setwatchlo.s'),
        # Require the dispatcher to end at ERET. Some splitters include the
        # thread cleanup and interrupt-mask code that follows it.
        '3c994631aaa63f51168e1a49f7cb26ec59bcd7392c6fc2a77b4e3eaafafa6b4f':
            ('__osDispatchThread', 380, False, 'os/exceptasm.s'),
        'e248b50ab051ccd65b9e8c6a7be7b2ab303897048922f84f433fc916631821ee':
            ('__osCleanupThread', 12, False, 'os/exceptasm.s'),
        '571a86ab329313610faed979a12764d0e386fd6d382f5c0b0c69eb2ee5e20f75':
            ('osSetIntMask', 160, False, 'os/setintmask.s'),
    },
}
_LIBULTRA['0f07d05f6696deb9df26481881723517833a134c'] = _LIBULTRA['cf806ff2603640a748fca5026ded28802f1f4a50']
# This complete interrupt-mask body agrees instruction by instruction with a
# known linked SDK build; only its two linked data addresses differ. Bind the
# digest to both the cartridge and its verified expanded analysis image.
_LIBULTRA['f8c7ae14df7341881346b1ceaf838d2219291279'] = {
    'edc0efe838c67cb9e72ccb30fe6d1dff36e113b8336b749cc830754949764dc0':
        ('osSetIntMask', 160, False, 'os/setintmask.s'),
}
_LIBULTRA['b31db97a665dcc5c1a100a886b1ca76eea565d8c'] = _LIBULTRA['f8c7ae14df7341881346b1ceaf838d2219291279']
# Both complete C bodies match the corresponding named Leo reboot routines in
# another build instruction by instruction; only their linked addresses differ.
# The two analysis images differ only in whether the final stage is decoded.
_LEO_REFERENCE = 'https://github.com/pret/pokestadium/blob/95e9b2ab4f96c42e9d208c3951aa7116e8ae02b1/src/libleo/bootdisk.c'
_LIBULTRA['28629c79a40c2b06d321d062dd080c3c9630a4be'] = {
    'cea0625215123a136bd3184b26a16c12e1824283511ffb9b222d3455d7f2a103':
        ('LeoBootGame', 316, True, _LEO_REFERENCE),
    '3d7fd92a4edf000a34f12ebb810f5c18524258d1b16a7dbe04f94e5312dced7b':
        ('__LeoBootGame2', 828, True, _LEO_REFERENCE),
}
_LIBULTRA['5fa5edaba83fc7f19b6e365b50fc6e14392baabf'] = _LIBULTRA['28629c79a40c2b06d321d062dd080c3c9630a4be']
# An N64 game linked with libgultra_rom 2.0I (GCC-built libultra; its __udivmoddi4 is in _KNOWN above): exceptasm.s
# and setintmask.s, compared word by word with the exceptasm.o and setintmask.o of the SDK's own libgultra_rom
# archives (2.0H, 2.0J and 2.0L). Every differing word is a relocated field in the game or the object, except one:
# __osException writes SP_CLR_INTR|SP_CLR_SIG3 (`ori t1, zero, 0x8008`) to SP_STATUS where 2.0H writes SP_CLR_INTR
# alone, which is ultralib's exceptasm.s for 2.0I. The split keeps the 16-byte preamble at the start of the
# handler's unit (1396 bytes); the preamble and the handler alone are listed too, and so are the dispatcher and the
# cleanup stub, which share a unit with alignment filler and __osLeoInterrupt (its C is named by library detection).
_LIBULTRA['697c1e895fc840826fcb6a6f37411a2af6d6f47c'] = {
    '2a48b9dba76d8ed53ed50067cc9dcee1239c34b5fc0fe374be01b0a31263a710':
        ('__osException', 1396, False, 'os/exceptasm.s'),
    '704d06051a19db1ef97ee8625745852427385dd9249f0fa312e35646cc453029':
        ('__osExceptionPreamble', 16, False, 'os/exceptasm.s'),
    '99e1c92e7cf1cfd232fb522c66a37541e9d9b158eb8bc51dbe469bcafb89512b':
        ('__osException', 1380, False, 'os/exceptasm.s'),
    '22cb00283a6371d22f5c66c95bee0c6907e2182048fa28faecd18239db396281':
        ('send_mesg', 240, False, 'os/exceptasm.s'),
    '37b1b2db0090e965a0bb4fb1acebc15cb2299d8215ef47c375894c493d6331eb':
        ('__osEnqueueAndYield', 264, False, 'os/exceptasm.s'),
    '25155223a339f4ca8df1be9adbd22688b0d1b77dfaf66ac651edcd5817da64ad':
        ('__osDispatchThread', 380, False, 'os/exceptasm.s'),
    'b9d4d1bc3ad8f7c05af98115b5828f6c53aaa75bdc5fd0c5339ff9c1e5b8da76':
        ('__osCleanupThread', 12, False, 'os/exceptasm.s'),
    '012c65c7bddb3281b60ae206830c42c12b75e3da9acbeaeae50a7536211d62b1':
        ('osSetIntMask', 160, False, 'os/setintmask.s'),
}
# Reviewed linked entries: the exception block agrees with a known SDK build,
# and the memory copy, LookAt and RDB helpers agree with their library sources.
_REVIEWED_IMAGE = '9672fa010a06adf01074c9720ee46031f5d9e101'
_REVIEWED_ENTRIES = (
    (0x560A0, 0x563C0, '3b658d3205867a5ab71eb35781e21e272b6dfa47afce083646da1960d1f5af19',
     'bcopy', False, 'libc/bcopy.s'),
    (0x563C0, 0x56920, '778588cbdef3da125fb6ff2f7a3e9b48a62a764957fe1c196b20e1edca26a0c8',
     'guLookAtReflectF', True, 'gu/lookatref.c'),
    (0x56920, 0x5698C, 'cb86a80ef42c01e10e97eeac3924cd3ae2a11d793a9754c57a7299f366c20ec9',
     'guLookAtReflect', True, 'gu/lookatref.c'),
    (0x5AB20, 0x5AB54, '072951807f98765f04fc200c49d312665844841e854a09d825c5d9117b9dc33a',
     '__osExceptionPreamble', False, 'os/exceptasm.s'),
    (0x5AB54, 0x5B520, '5688db340e243cac7219cad2ef9de9b980c922c511851e516e45cc2ac14fa168',
     '__osException', False, 'os/exceptasm.s'),
    (0x5B520, 0x5B610, '44a5811acd6c9d8c624ab8da48e6c3bad35d96c86856fceabc92e0a42d42635c',
     'send_mesg', False, 'os/exceptasm.s'),
    (0x5B770, 0x5B8EC, '8f818460db32a9bf40fef16a41ecfc0058072e6d40cdc4d090d74c8f2f24c4d6',
     '__osDispatchThread', False, 'os/exceptasm.s'),
    (0x5B8EC, 0x5B8F8, '9b418ced657ef8b811832ed16cab49bf4c01c7217a236fd3e856b9ed8311daf5',
     '__osCleanupThread', False, 'os/exceptasm.s'),
    (0x5B900, 0x5B974, 'aa8a7d45246e34dab1dec1a77349a9cd2cf9d19224c09ec31c3ab37f00934fc6',
     'osInitRdb', True, 'os/initrdb.c'),
)
_LIBULTRA[_REVIEWED_IMAGE] = {
    digest: (name, end - start, from_c, source)
    for start, end, digest, name, from_c, source in _REVIEWED_ENTRIES
}
# A split can trim the final alignment nop from the memory-copy routine.
_LIBULTRA[_REVIEWED_IMAGE]['7a8576245f42a86f8db2583eda5f1e2ae908120fa2abda59d18eb9e53c614ad5'] = (
    'bcopy', 796, False, 'libc/bcopy.s',
)
# The original report can still have adjacent SDK entries in one unit.
_REVIEWED_BLOCKS = (
    (0x560A0, 0x5698C, '317b9dd7244850c34d5f651c712c83a407f84d356c77251d22a813021f3fff91'),
    (0x5AB20, 0x5B610, '639af5884afddda838418fa701108bc172cf25307a9ce7e914963cb7620cdb65'),
    (0x5B770, 0x5B974, 'd5f5ae7a9075d1f6db1fc5e63d7b57ba2188bdf394eae6decd810168e950e379'),
)

SIZES = tuple(sorted({size for entries in _KNOWN.values() for _, size in entries.values()}
                     | {entry[1] for entries in _LIBULTRA.values() for entry in entries.values()}))


def assembly_fingerprints(image: bytes) -> dict[int, set[str]]:
    """Full linked assembly digests for this exact image, grouped by body size."""
    entries = _LIBULTRA.get(hashlib.sha1(image).hexdigest(), {})
    result = {}
    for digest, (_, size, from_c, _) in entries.items():
        if not from_c:
            result.setdefault(size, set()).add(digest)
    return result


def identify(code: bytes, image_sha1: str) -> dict | None:
    if len(code) not in SIZES:
        return None
    digest = hashlib.sha256(code).hexdigest()
    entry = _LIBULTRA.get(image_sha1, {}).get(digest)
    if entry:
        name, size, from_c, file = entry
        corpus = '64DD Leo C library' if file == _LEO_REFERENCE else 'libultra C library' if from_c else 'libultra handwritten assembly'
        reference = {'reference': file if file == _LEO_REFERENCE else f'https://github.com/decompals/ultralib/blob/main/src/{file}'}
    else:
        runtime = _KNOWN.get(image_sha1, {}).get(digest)
        if runtime is None:
            return None
        name, size = runtime
        from_c, corpus, reference = True, CORPUS, {}
    if size != len(code):
        return None
    return {'name': name, 'names': [name], 'corpus': corpus, 'bytes': size, 'image_sha1': image_sha1,
            'target_sha256': digest, 'from_c': from_c, **reference}


# ERET ends the dispatcher. The cleanup stub calls osDestroyThread and
# never returns. The next aligned entry reads and updates interrupt masks.
_MERGED_SCHEDULER = '7d564e31a6368dd0ec8d03a12c38dbf239fd9295dcf26a9f4bdcf3c4fcc79fce'


def split_scheduler(result, image_sha1: str) -> None:
    """Split a specifically verified merged scheduler target during ROM analysis."""
    if digest := _CLEANUP_WITH_PADDING.get(image_sha1):
        _split_cleanup_padding(result,digest)
        return
    if image_sha1 != _LINKED_IMAGE:
        return
    from ...rom.split import split_function

    for index, fn in enumerate(result.functions):
        if fn.size != 556:
            continue
        code = b''.join(line.word.to_bytes(4, 'big') for line in fn.lines)
        if hashlib.sha256(code).hexdigest() != _MERGED_SCHEDULER:
            continue
        cleanup, mask = fn.vram + 380, fn.vram + 396
        dispatch, tail = split_function(fn, cleanup, f'func_{cleanup:08X}')
        cleanup_fn, mask_fn = split_function(tail, mask, f'func_{mask:08X}')
        result.functions[index:index + 1] = [dispatch, cleanup_fn, mask_fn]
        return


_CLEANUP_WITH_PADDING = {
    _LINKED_CLEANUP_THREE_WORDS:
        'd246ea272f63bc5f3ee83b0a97d7bb5ea38571e55607676a9ef028f414642b61',
    _LINKED_CLEANUP_SLOT:
        '5e1020780847e0662b9f6d8a5f68456a8c2cb7c2575181bd253b217024738a42',
    'aa576624f2a66034cb0d6e621ba16a0d3beaca3a':
        '68cdef5461e1450d4fadc5c4fc480fc9e828e9a874925593bfd890aa18583e53',
    '4f1b8635322190bb3d0c6fc7d3ba844941f05574':
        '3eaf77212e85954523bcb217d98360d57d19247e28009cf659932a27399d7db0',
}


def _split_cleanup_padding(result,digest):
    from ...rom.split import split_function

    for index, (fn, padding) in enumerate(zip(result.functions, result.functions[1:])):
        if (fn.size not in (388, 392) or padding.size != 4 or padding.rom != fn.rom+fn.size
                or padding.vram != fn.vram+fn.size or padding.vram in result.named.values()):
            continue
        code = b''.join(line.word.to_bytes(4, 'big') for line in (*fn.lines, *padding.lines))
        if hashlib.sha256(code).hexdigest() != digest:
            continue
        # The dispatcher ends at ERET. The following cleanup stub destroys its
        # own thread and cannot return to the alignment word after its call.
        cleanup = fn.vram+380
        head, tail = split_function(fn, cleanup, f'func_{cleanup:08X}')
        result.functions[index:index+2] = [head, tail]
        return


def reviewed_spans(image: bytes):
    """SDK spans for verified exports, including legacy merged report units."""
    if hashlib.sha1(image).hexdigest() != _REVIEWED_IMAGE:
        return
    for start, end, digest in _REVIEWED_BLOCKS:
        if hashlib.sha256(image[start:end]).hexdigest() == digest:
            yield start, end


def entry_cuts(image: bytes) -> tuple[int, ...]:
    """Where the reviewed entries start and end, inside the reviewed blocks whose bytes this image has. A project
    imported before an entry was reviewed kept the merged function (an N64 racing game's 516-byte dispatcher held
    __osCleanupThread and osInitRdb, the C after it); its entry fixes cut it here."""
    spans = tuple(reviewed_spans(image))
    return tuple(sorted({bound for start, end, *_ in _REVIEWED_ENTRIES for bound in (start, end)
                         if any(lo <= start and end <= hi for lo, hi in spans)}))


def split_reviewed_entries(result, image: bytes) -> None:
    """Separate the reviewed SDK entry points when the disassembler merged them."""
    spans = tuple(reviewed_spans(image))
    if not spans:
        return
    from ...rom.split import split_function

    cuts = sorted({bound for start, end, *_ in _REVIEWED_ENTRIES for bound in (start, end)})
    functions = []
    for fn in result.functions:
        if fn.rom is None:
            functions.append(fn)
            continue
        boundaries = [cut for cut in cuts if fn.rom < cut < fn.rom + fn.size]
        if boundaries and any(start <= fn.rom and fn.rom + fn.size <= end for start, end in spans):
            body = b''.join(line.word.to_bytes(4, 'big') for line in fn.lines)
            if body == image[fn.rom:fn.rom + fn.size]:
                for cut in boundaries:
                    address = fn.vram + cut - fn.rom
                    head, fn = split_function(fn, address, f'func_{address:08X}')
                    if any(line.word for line in head.lines):
                        functions.append(head)
        functions.append(fn)
    result.functions[:] = functions
