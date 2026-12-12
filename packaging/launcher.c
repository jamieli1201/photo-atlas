// CPython 3.12 is part of the application. Never search PATH or load user-site packages.
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <shellapi.h>
int WINAPI wWinMain(HINSTANCE inst, HINSTANCE prev, LPWSTR cmd, int show) {
    wchar_t path[32768];
    DWORD length = GetModuleFileNameW(NULL, path, 32768);
    if (!length || length >= 32740) return 1;
    wchar_t *base = wcsrchr(path, L'\\');
    if (!base) return 1;
    wcscpy(base+1, L"python312.dll");
    HMODULE lib = LoadLibraryExW(path, NULL, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
    int (*run)(int, wchar_t **) = lib ? (void *)GetProcAddress(lib, "Py_Main") : NULL;
    if (!run) {
        MessageBoxW(NULL, L"Reinstall Photo Atlas to restore the included Python runtime.", L"Photo Atlas", MB_ICONERROR);
        return 1;
    }
    int argc;
    wchar_t **argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (!argv) return 1;
    wchar_t **args = calloc(argc+5, sizeof(*args));
    if (!args) return 1;
    args[0] = argv[0]; args[1] = L"-I"; args[2] = L"-B";
    args[3] = L"-m"; args[4] = L"photo_atlas.bundle";
    for (int i=1; i<argc; ++i) args[i+4] = argv[i];
    return run(argc+4, args);
}
#else
#include <dlfcn.h>
#include <limits.h>
#include <string.h>
#include <mach-o/dyld.h>
int main(int argc, char **argv) {
    char path[PATH_MAX], root[PATH_MAX], dylib[PATH_MAX];
    uint32_t length = sizeof(path);
    if (_NSGetExecutablePath(path, &length)) return 1;
    char *slash = strrchr(path, '/');
    if (!slash || (size_t)(slash-path) + 64 >= PATH_MAX) return 1;
    strcpy(slash, "/../Resources/python");
    if (!realpath(path, root)) return 1;
    if (snprintf(dylib, sizeof(dylib), "%s/lib/libpython3.12.dylib", root) >= PATH_MAX) return 1;
    void *lib = dlopen(dylib, RTLD_NOW | RTLD_GLOBAL);
    if (!lib) { fprintf(stderr, "%s\n", dlerror()); return 1; }
    wchar_t *(*decode)(const char *, size_t *) = dlsym(lib, "Py_DecodeLocale");
    void (*set_home)(const wchar_t *) = dlsym(lib, "Py_SetPythonHome");
    int (*run)(int, char **) = dlsym(lib, "Py_BytesMain");
    if (!decode || !set_home || !run) return 1;
    wchar_t *home = decode(root, NULL);
    if (!home) return 1;
    set_home(home);
    char **args = calloc(argc+5, sizeof(*args));
    if (!args) return 1;
    args[0] = argv[0]; args[1] = "-I"; args[2] = "-B";
    args[3] = "-m"; args[4] = "photo_atlas.bundle";
    for (int i=1; i<argc; ++i) args[i+4] = argv[i];
    return run(argc+4, args);
}
#endif
