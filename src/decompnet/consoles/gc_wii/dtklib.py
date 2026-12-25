"""The function names decomp-toolkit's signatures can give, and the library each is from.

decomp-toolkit (dtk, pinned in toolchains.toml) analyses every program and module of a GameCube or Wii game and
matches part of its code against signatures of its own (assets/signatures/*.yml, compiled into its binary):
Nintendo's SDK (Dolphin OS, DVD, EXI, SI, VI, GX, NAND and IOS, the program's start-up code), MetroTRK, Metrowerks'
C library (MSL: printf and the rest) and its runtime (memset, memcpy, the C++ start-up and exception code). A match
names the function in symbols.txt, and the functions it calls too, from the signature's relocations: the entry
function's signature names the functions it calls, and a name the project already has is checked against its
signature and its sub-symbols named on the next run. Nothing in dtk's output says a name came from a signature, so
telling them apart is this table: the names its signatures can give, matched against the functions of symbols.txt
(scratch.library_functions).

Some names dtk gives are deliberately not in it, because the function behind them is the game's own: `main` and
`__init_user`, which __start's signature names the calls to, and `OSReport` and `OSPanic`, which signatures name as
the functions they call but which games often replace with their own (public decomps of two games keep theirs in
the game's code). Everything here is library code, which the game's authors didn't write: agents would spend
compiles on it without the library's own build, and progress counts it as the game's (ROADMAP.md, "Kernel and SDK
library code set aside and named").

The names are as of dtk's pinned version (DTK_VERSION, which tests/test_scope.py checks against toolchains.toml):
every name of kind Function from its assets/signatures/*.yml, plus the ones its source reads at the entry point,
.ctors, .dtors and __init_user (src/analysis/signatures.rs). Each name's library is where public dtk decomps of
GameCube and Wii games keep its source file (dolphin/ or revolution/, MetroTRK/, MSL/, Runtime/); a name none of
them has is given the library of the signature that names it. When the pin moves, make the table again the same way
and check the new names by hand.
"""

from __future__ import annotations

DTK_VERSION = "v1.8.4"  # the dtk the table is made from (toolchains.toml's [dtk] source)
DTK_WHY = "as dtk's signatures match it"  # the end of every reason this table's users write: their own entries

SDK, TRK = "Nintendo's SDK", "MetroTRK"
MSL, RUNTIME = "Metrowerks' C library (MSL)", "Metrowerks' runtime"
SDK_OR_MSL = "Nintendo's SDK on Wii, Metrowerks' C library (MSL) on GameCube"  # exit: where each keeps it

SIGNATURES = {
    "AMC_IsStub": SDK, "AddReqInfo": SDK, "AlarmHandler": SDK, "AlarmHandlerForTimeout": SDK, "BATConfig": SDK,
    "CheckFirmare": SDK, "CheckTargets": SDK, "ClearArena": SDK, "ClearConfBuf": SDK, "ClearMEM2Arena": SDK,
    "Config24MB": SDK, "Config48MB": SDK, "Convert": SDK, "CoverAlarmHandler": SDK, "DBClose": SDK, "DBInit": SDK,
    "DBInitComm": SDK, "DBInitInterrupts": SDK, "DBOpen": SDK, "DBPrintf": SDK, "DBQueryData": SDK, "DBRead": SDK,
    "DBWrite": SDK, "DCEnable": SDK, "DCFlushRange": SDK, "DCFlushRangeNoSync": SDK, "DCInvalidateRange": SDK,
    "DCZeroRange": SDK, "DMAErrorHandler": SDK, "DVDGetCommandBlockStatus": SDK, "DVDGetDriveStatus": SDK,
    "DVDInit": SDK, "DVDInquiryAsync": SDK, "DVDLowGetImmBufferReg": SDK, "DVDLowInit": SDK,
    "DVDLowMaskCoverInterrupt": SDK, "DVDLowPrepareStatusRegister": SDK, "DVDLowReportKey": SDK,
    "DVDLowRequestError": SDK, "DVDLowReset": SDK, "DVDLowStopMotor": SDK, "DVDLowUnencryptedRead": SDK,
    "DVDLowUnmaskStatusInterrupts": SDK, "DVDLowWaitCoverClose": SDK, "DVDReadDiskID": SDK, "DVDReset": SDK,
    "DVDSetAutoFatalMessaging": SDK, "DecrementerExceptionCallback": SDK, "DecrementerExceptionHandler": SDK,
    "DisableWriteGatherPipe": SDK, "ESP_CloseLib": SDK, "ESP_DiGetTicketView": SDK, "ESP_DiGetTmd": SDK,
    "ESP_GetDataDir": SDK, "ESP_GetTitleId": SDK, "ESP_InitLib": SDK, "EXI2_EnableInterrupts": SDK, "EXI2_Init": SDK,
    "EXI2_Poll": SDK, "EXI2_ReadN": SDK, "EXI2_Reserve": SDK, "EXI2_Unreserve": SDK, "EXI2_WriteN": SDK,
    "EXIClearInterrupts": SDK, "EXIDeselect": SDK, "EXIDetach": SDK, "EXIDma": SDK, "EXIGetID": SDK, "EXIImm": SDK,
    "EXIInit": SDK, "EXIIntrruptHandler": SDK, "EXILock": SDK, "EXIProbe": SDK, "EXIProbeReset": SDK, "EXISelect": SDK,
    "EXISync": SDK, "EXIUnlock": SDK, "EXTIntrruptHandler": SDK, "EnableMetroTRKInterrupts": TRK,
    "EnableWriteGatherPipe": SDK, "ErrorCode2Num": SDK, "ExternalInterruptHandler": SDK, "GXClearBoundingBox": SDK,
    "GXClearVtxDesc": SDK, "GXEnableTexOffsets": SDK, "GXInit": SDK, "GXInitFifoBase": SDK,
    "GXInitTexCacheRegion": SDK, "GXInitTlutRegion": SDK, "GXInvalidateTexAll": SDK, "GXInvalidateVtxCache": SDK,
    "GXLoadNrmMtxImm": SDK, "GXLoadPosMtxImm": SDK, "GXLoadTexMtxImm": SDK, "GXPokeAlphaMode": SDK,
    "GXPokeAlphaRead": SDK, "GXPokeAlphaUpdate": SDK, "GXPokeBlendMode": SDK, "GXPokeColorUpdate": SDK,
    "GXPokeDither": SDK, "GXPokeDstAlpha": SDK, "GXPokeZMode": SDK, "GXSetAlphaCompare": SDK, "GXSetAlphaUpdate": SDK,
    "GXSetBlendMode": SDK, "GXSetCPUFifo": SDK, "GXSetChanAmbColor": SDK, "GXSetChanCtrl": SDK,
    "GXSetChanMatColor": SDK, "GXSetClipMode": SDK, "GXSetCoPlanar": SDK, "GXSetColorUpdate": SDK,
    "GXSetCopyClamp": SDK, "GXSetCopyClear": SDK, "GXSetCopyFilter": SDK, "GXSetCullMode": SDK, "GXSetCurrentMtx": SDK,
    "GXSetDispCopyDst": SDK, "GXSetDispCopyFrame2Field": SDK, "GXSetDispCopyGamma": SDK, "GXSetDispCopySrc": SDK,
    "GXSetDispCopyYScale": SDK, "GXSetDither": SDK, "GXSetDstAlpha": SDK, "GXSetFieldMask": SDK, "GXSetFieldMode": SDK,
    "GXSetFog": SDK, "GXSetFogRangeAdj": SDK, "GXSetGPFifo": SDK, "GXSetIndTexCoordScale": SDK, "GXSetLineWidth": SDK,
    "GXSetMisc": SDK, "GXSetNumChans": SDK, "GXSetNumIndStages": SDK, "GXSetNumTevStages": SDK, "GXSetNumTexGens": SDK,
    "GXSetPixelFmt": SDK, "GXSetPointSize": SDK, "GXSetScissor": SDK, "GXSetScissorBoxOffset": SDK,
    "GXSetTevDirect": SDK, "GXSetTevKAlphaSel": SDK, "GXSetTevKColorSel": SDK, "GXSetTevOp": SDK, "GXSetTevOrder": SDK,
    "GXSetTevSwapMode": SDK, "GXSetTevSwapModeTable": SDK, "GXSetTexCoordGen2": SDK, "GXSetTexRegionCallback": SDK,
    "GXSetTlutRegionCallback": SDK, "GXSetVerifyCallback": SDK, "GXSetViewport": SDK, "GXSetZCompLoc": SDK,
    "GXSetZMode": SDK, "GXSetZTexture": SDK, "GetR2__Fv": RUNTIME, "GetTypeCallback": SDK, "Hu_IsStub": SDK,
    "ICEnable": SDK, "ICFlashInvalidate": SDK, "ICInvalidateRange": SDK, "IOS_Close": SDK, "IOS_IoctlAsync": SDK,
    "IOS_Ioctlv": SDK, "IOS_Open": SDK, "IOS_OpenAsync": SDK, "IPCCltInit": SDK, "IPCGetBufferHi": SDK,
    "IPCGetBufferLo": SDK, "IPCInit": SDK, "IPCInterruptHandler": SDK, "IPCReadReg": SDK, "IPCSetBufferLo": SDK,
    "IPCWriteReg": SDK, "IPCiProfInit": SDK, "IPCiProfQueueReq": SDK, "ISFS_Open": SDK, "ISFS_OpenAsync": SDK,
    "ISFS_OpenLib": SDK, "InitMetroTRK": TRK, "InitMetroTRKCommTable": TRK, "InitMetroTRK_BBA": TRK,
    "InitializeProgramEndTrap": TRK, "InquiryCallback": SDK, "InsertAlarm": SDK, "KillThreads": SDK, "L2Enable": SDK,
    "L2GlobalInvalidate": SDK, "L2Init": SDK, "LCDisable": SDK, "MEMIntrruptHandler": SDK, "MWTRACE": TRK,
    "MemClear": SDK, "NANDInit": SDK, "NANDLoggingAddMessageAsync": SDK, "NANDPrivateCreateDirAsync": SDK,
    "NANDPrivateOpenAsync": SDK, "NANDSetAutoErrorMessaging": SDK, "NWC24SuspendScheduler": SDK,
    "NWC24iPrepareShutdown": SDK, "NWC24iSetRtcCounter_": SDK, "NWC24iSynchronizeRtcCounter": SDK,
    "OSAllocFromMEM1ArenaLo": SDK, "OSCachedToPhysical": SDK, "OSCancelThread": SDK, "OSCheckAlarmQueue": SDK,
    "OSClearContext": SDK, "OSClearStack": SDK, "OSCreateAlarm": SDK, "OSDefaultExceptionHandler": SDK,
    "OSDisableInterrupts": SDK, "OSDisableScheduler": SDK, "OSDumpContext": SDK, "OSEnableInterrupts": SDK,
    "OSEnableScheduler": SDK, "OSExceptionInit": SDK, "OSExceptionVector": SDK, "OSFatal": SDK, "OSGetAppType": SDK,
    "OSGetArenaHi": SDK, "OSGetArenaLo": SDK, "OSGetConsoleSimulatedMem1Size": SDK,
    "OSGetConsoleSimulatedMem2Size": SDK, "OSGetConsoleSimulatedMemSize": SDK, "OSGetConsoleType": SDK,
    "OSGetGbsMode": SDK, "OSGetMEM1ArenaHi": SDK, "OSGetMEM1ArenaLo": SDK, "OSGetMEM2ArenaHi": SDK,
    "OSGetMEM2ArenaLo": SDK, "OSGetPhysicalMem2Size": SDK, "OSGetPhysicalMemSize": SDK, "OSGetResetCode": SDK,
    "OSGetStackPointer": SDK, "OSGetTick": SDK, "OSGetTime": SDK, "OSInit": SDK, "OSInitAlarm": SDK,
    "OSInitMutexQueue": SDK, "OSInitThreadQueue": SDK, "OSLoadContext": SDK, "OSPhysicalToCached": SDK,
    "OSPhysicalToUncached": SDK, "OSPlayTimeIsLimited": SDK, "OSRegisterResetFunction": SDK,
    "OSRegisterShutdownFunction": SDK, "OSRegisterVersion": SDK, "OSResetSystem": SDK, "OSRestoreInterrupts": SDK,
    "OSReturnToMenu": SDK, "OSSaveFPUContext": SDK, "OSSetAlarm": SDK, "OSSetArenaHi": SDK, "OSSetArenaLo": SDK,
    "OSSetCurrentContext": SDK, "OSSetCurrentThread": SDK, "OSSetErrorHandler": SDK, "OSSetFontEncode": SDK,
    "OSSetGbsMode": SDK, "OSSetMEM1ArenaHi": SDK, "OSSetMEM1ArenaLo": SDK, "OSSetMEM2ArenaHi": SDK,
    "OSSetMEM2ArenaLo": SDK, "OSSetPeriodicAlarm": SDK, "OSSleepThread": SDK, "OSSwitchFPUContext": SDK,
    "OpenCallbackFromReload": SDK, "PPCDisableSpeculation": SDK, "PPCHalt": SDK, "PPCMffpscr": SDK, "PPCMfhid0": SDK,
    "PPCMfhid2": SDK, "PPCMfl2cr": SDK, "PPCMfmsr": SDK, "PPCMtdec": SDK, "PPCMtfpscr": SDK, "PPCMthid2": SDK,
    "PPCMthid4": SDK, "PPCMtl2cr": SDK, "PPCMtmmcr0": SDK, "PPCMtmmcr1": SDK, "PPCMtmsr": SDK, "PPCMtpmc1": SDK,
    "PPCMtpmc2": SDK, "PPCMtpmc3": SDK, "PPCMtpmc4": SDK, "PPCMtwpar": SDK, "PPCSetFpNonIEEEMode": SDK,
    "PlayRecordCallback": SDK, "REXInit": SDK, "RSOStaticLocateObject": SDK, "ReadSram": SDK, "RealMode": SDK,
    "ReportOSInfo": SDK, "ReserveEXI2Port": TRK, "Reset": SDK, "SCCheckStatus": SDK, "SCGetCounterBias": SDK,
    "SCGetLanguage": SDK, "SCInit": SDK, "SCReloadConfFileAsync": SDK, "SIGetType": SDK, "SIInit": SDK,
    "SIInterruptHandler": SDK, "SIIntrruptHandler": SDK, "SISetSamplingRate": SDK, "SISetXY": SDK, "SITransfer": SDK,
    "SelectThread": SDK, "SetBgJobStatus": SDK, "SetExiInterruptMask": SDK, "SetInterruptMask": SDK,
    "SetTimeoutAlarm": SDK, "SetTimer": SDK, "ShowMessage": SDK, "TCIntrruptHandler": SDK, "TRKDestructEvent": TRK,
    "TRKDispatchMessage": TRK, "TRKEXICallBack": TRK, "TRKExceptionHandler": TRK, "TRKGetBuffer": TRK,
    "TRKGetInput": TRK, "TRKGetNextEvent": TRK, "TRKHandleRequestEvent": TRK, "TRKHandleSupportEvent": TRK,
    "TRKIdle": TRK, "TRKInitializeDispatcher": TRK, "TRKInitializeEndian": TRK, "TRKInitializeEventQueue": TRK,
    "TRKInitializeIntDrivenUART": TRK, "TRKInitializeMessageBuffers": TRK, "TRKInitializeNub": TRK,
    "TRKInitializeSerialHandler": TRK, "TRKInitializeTarget": TRK, "TRKInterruptHandler": TRK,
    "TRKInterruptHandlerEnableInterrupts": TRK, "TRKLoadContext": TRK, "TRKNubMainLoop": TRK, "TRKNubWelcome": TRK,
    "TRKPostInterruptEvent": TRK, "TRKRestoreExtended1Block": TRK, "TRKSaveExtended1Block": TRK, "TRKSwapAndGo": TRK,
    "TRKTargetContinue": TRK, "TRKTargetInterrupt": TRK, "TRKTargetSetInputPendingPtr": TRK,
    "TRKTargetSetStopped": TRK, "TRKTargetStopped": TRK, "TRKTargetSupportRequest": TRK, "TRKTerminateNub": TRK,
    "TRKUARTInterruptHandler": TRK, "TRK_board_display": TRK, "TRK_main": TRK, "UnlockSram": SDK,
    "UnlockedHandler": SDK, "UnreserveEXI2Port": TRK, "VAR_getInt": MSL, "VAR_isInitialized": MSL,
    "VIGetTvFormat": SDK, "_ES_CloseLib": SDK, "_ES_GetDataDir": SDK, "_ES_GetTitleId": SDK, "_ES_InitLib": SDK,
    "_ExitProcess": SDK, "__AIClockInit": SDK, "__DBExceptionDestination": SDK, "__DBIsExceptionMarked": SDK,
    "__DVDCheckDevice": SDK, "__DVDCheckWaitingQueue": SDK, "__DVDClearWaitingQueue": SDK, "__DVDFSInit": SDK,
    "__DVDGetCoverStatus": SDK, "__DVDInitWA": SDK, "__DVDInterruptHandler": SDK, "__DVDLowSetWAType": SDK,
    "__DVDPopWaitingQueue": SDK, "__DVDPrepareReset": SDK, "__DVDPushWaitingQueue": SDK,
    "__DVDShowDeviceErrorMessage": SDK, "__DVDShowFatalMessage": SDK, "__DVDStoreErrorCode": SDK, "__EXIAttach": SDK,
    "__EXIProbe": SDK, "__FileWrite": MSL, "__GXDefaultTexRegionCallback": SDK, "__GXDefaultTlutRegionCallback": SDK,
    "__GXDefaultVerifyCallback": SDK, "__GXFifoInit": SDK, "__GXFlushTextureState": SDK, "__GXInitGX": SDK,
    "__GXInitRevisionBits": SDK, "__GXPEInit": SDK, "__GXSetIndirectMask": SDK, "__GXSetTmemConfig": SDK,
    "__NANDPrintErrorMessage": SDK, "__NANDShowErrorMessage": SDK, "__OSCacheInit": SDK, "__OSCallResetFunctions": SDK,
    "__OSCallShutdownFunctions": SDK, "__OSClearRTCFlags": SDK, "__OSContextInit": SDK, "__OSDBINTSTART": SDK,
    "__OSDBIntegrator": SDK, "__OSDBJUMPSTART": SDK, "__OSDBJump": SDK, "__OSDefaultPowerCallback": SDK,
    "__OSDefaultResetCallback": SDK, "__OSDoHotReset": SDK, "__OSEVStart": SDK, "__OSEnableBarnacle": SDK,
    "__OSFPRInit": SDK, "__OSGetDiscState": SDK, "__OSGetExceptionHandler": SDK, "__OSGetExecParams": SDK,
    "__OSGetIOSRev": SDK, "__OSGetPlayTime": SDK, "__OSGetPlayTimeCurrent": SDK, "__OSGetRTCFlags": SDK,
    "__OSGetSystemTime": SDK, "__OSHotReset": SDK, "__OSHotResetForError": SDK, "__OSInitAlarm": SDK,
    "__OSInitAudioSystem": SDK, "__OSInitIPCBuffer": SDK, "__OSInitMemoryProtection": SDK, "__OSInitNet": SDK,
    "__OSInitPlayTime": SDK, "__OSInitSTM": SDK, "__OSInitSram": SDK, "__OSInitSystemCall": SDK,
    "__OSInterruptInit": SDK, "__OSLaunchMenu": SDK, "__OSLoadFPUContext": SDK, "__OSLockSram": SDK,
    "__OSLockSramEx": SDK, "__OSMaskInterrupts": SDK, "__OSModuleInit": SDK, "__OSPSInit": SDK,
    "__OSPlayTimeAlarmExpired": SDK, "__OSReadStateFlags": SDK, "__OSReboot": SDK, "__OSRegisterStateEvent": SDK,
    "__OSReschedule": SDK, "__OSResetSWInterruptHandler": SDK, "__OSReturnToMenu": SDK,
    "__OSReturnToMenuForError": SDK, "__OSSaveFPUContext": SDK, "__OSSetExceptionHandler": SDK,
    "__OSSetInterruptHandler": SDK, "__OSShutdownDevices": SDK, "__OSStartPlayRecord": SDK,
    "__OSStateEventHandler": SDK, "__OSStopAudioSystem": SDK, "__OSStopPlayRecord": SDK, "__OSSyncSram": SDK,
    "__OSThreadInit": SDK, "__OSUnRegisterStateEvent": SDK, "__OSUnhandledException": SDK, "__OSUnlockSram": SDK,
    "__OSUnlockSramEx": SDK, "__OSUnmaskInterrupts": SDK, "__OSWriteExpiredFlagIfSet": SDK, "__OSWriteStateFlags": SDK,
    "__PADDisableRecalibration": SDK, "__SCGetConfBuf": SDK, "__SCGetConfBufSize": SDK, "__StringWrite": MSL,
    "__VISetRGBModeImm": SDK, "__begin_critical_region": MSL, "__check_pad3": SDK, "__close_all": MSL,
    "__copy_rom_section": SDK, "__destroy_global_chain": RUNTIME, "__div2i": RUNTIME, "__div2u": RUNTIME,
    "__end_critical_region": MSL, "__exit": MSL, "__fill_mem": RUNTIME, "__fini_cpp": SDK,
    "__fini_cpp_exceptions": RUNTIME, "__flush_buffer": MSL, "__flush_cache": SDK, "__fstLoad": SDK, "__fwrite": MSL,
    "__get_debug_bba": SDK, "__init_bss_section": SDK, "__init_cpp": SDK, "__init_cpp_exceptions": RUNTIME,
    "__init_data": SDK, "__init_hardware": SDK, "__init_registers": SDK, "__ios_Ipc1": SDK, "__ios_Ipc2": SDK,
    "__ios_Open": SDK, "__ipcQueueRequest": SDK, "__ipcSendRequest": SDK, "__kill_critical_regions": MSL,
    "__memrchr": MSL, "__mod2u": RUNTIME, "__msl_runtime_constraint_violation_s": MSL, "__my_flush_cache": SDK,
    "__pformatter": MSL, "__prep_buffer": MSL, "__register_atexit": MSL, "__register_fragment": RUNTIME,
    "__register_global_object": RUNTIME, "__set_debug_bba": SDK, "__shl2i": RUNTIME, "__start": SDK,
    "__stdio_atexit": MSL, "__unregister_fragment": RUNTIME, "__va_arg": RUNTIME, "_fseek": MSL, "_isfsFuncCb": SDK,
    "asyncRoutine": SDK, "cb": SDK, "cbForNandCreateDir": SDK, "cbForPrepareStatusRegister": SDK,
    "cbForStateError": SDK, "cbForStateMotorStopped": SDK, "cbForStoreErrorCode1": SDK, "ddh_cc_close": TRK,
    "ddh_cc_initialize": TRK, "ddh_cc_initinterrupts": TRK, "ddh_cc_open": TRK, "ddh_cc_peek": TRK,
    "ddh_cc_post_stop": TRK, "ddh_cc_pre_continue": TRK, "ddh_cc_read": TRK, "ddh_cc_shutdown": TRK,
    "ddh_cc_write": TRK, "doTransactionCallback": SDK, "double2hex": MSL, "exit": SDK_OR_MSL, "float2str": MSL,
    "fseek": MSL, "fwide": MSL, "fwrite": MSL, "gdev_cc_close": TRK, "gdev_cc_initialize": TRK,
    "gdev_cc_initinterrupts": TRK, "gdev_cc_open": TRK, "gdev_cc_peek": TRK, "gdev_cc_post_stop": TRK,
    "gdev_cc_pre_continue": TRK, "gdev_cc_read": TRK, "gdev_cc_shutdown": TRK, "gdev_cc_write": TRK,
    "iosAllocAligned": SDK, "iosCreateHeap": SDK, "iosFree": SDK, "ipcFree": SDK, "issueCommand": SDK, "long2str": MSL,
    "longlong2str": MSL, "lowCallback": SDK, "memchr": MSL, "memcpy": RUNTIME, "memmove": MSL, "memset": RUNTIME,
    "memset_generic": RUNTIME, "nandConvertErrorCode": SDK, "nandConvertPath": SDK, "nandGenerateAbsPath": SDK,
    "nandGetHeadToken": SDK, "nandIsInitialized": SDK, "nandIsPrivatePath": SDK, "nandIsRelativePath": SDK,
    "nandLoggingCallback": SDK, "nandOpen": SDK, "nandOpenCallback": SDK, "nandReportErrorCode": SDK,
    "newContext": SDK, "nextCommandBuf": SDK, "nvfprintf": MSL, "parse_format": MSL, "printf": MSL,
    "reserveFileDescriptor": SDK, "sprintf": MSL, "stateBusy": SDK, "stateCoverClosed": SDK, "stateError": SDK,
    "stateMotorStopped": SDK, "stateReady": SDK, "strchr": MSL, "strcpy": MSL, "strlen": MSL, "strncpy": MSL,
    "strnlen": SDK, "udp_cc_close": TRK, "udp_cc_initialize": TRK, "udp_cc_open": TRK, "udp_cc_peek": TRK,
    "udp_cc_post_stop": TRK, "udp_cc_pre_continue": TRK, "udp_cc_read": TRK, "udp_cc_shutdown": TRK,
    "udp_cc_write": TRK, "usr_put_initialize": TRK, "vprintf": MSL, "vsnprintf": MSL, "vsprintf": MSL, "wcstombs": MSL,
}
