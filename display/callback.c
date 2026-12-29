// SwDeviceCreate pins the module that owns the callback. A managed delegate
// is a runtime thunk and has no image for Windows to pin. One device per process.
static int status = 1; // pending, S_OK = 0, failure = negative HRESULT

__declspec(dllexport) void __stdcall Created(void *device, int hr, void *context, const unsigned short *id) {
    __atomic_store_n(&status, hr, __ATOMIC_RELEASE);
}

__declspec(dllexport) int __stdcall CreationStatus(void) {
    return __atomic_load_n(&status, __ATOMIC_ACQUIRE);
}

int __stdcall DllMain(void *module, unsigned long reason, void *reserved) {
    return 1;
}
