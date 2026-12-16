/* =========================================================================
 * native_host/xeno_launcher.c — Ultra-Light (<50 KB) Native Win32 Launcher
 *
 * Launches XENO-Browser v5.0 in native WebView2 desktop mode with zero
 * PyInstaller unpack delay and zero black console window (-mwindows).
 *
 * Build (Windows MinGW):
 *   gcc -O3 -Wall -Wextra -Werror -mwindows native_host/xeno_launcher.c -o dist/xeno-browser-lite.exe
 * ========================================================================= */
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>

int WINAPI WinMain(HINSTANCE hInst, HINSTANCE hPrev, LPSTR lpCmd, int nShow) {
    (void)hInst; (void)hPrev; (void)nShow;
    char exe_dir[MAX_PATH];
    DWORD n = GetModuleFileNameA(NULL, exe_dir, MAX_PATH);
    if (n == 0 || n >= MAX_PATH) return 1;
    char *slash = NULL;
    for (char *p = exe_dir; *p; p++) {
        if (*p == '\\' || *p == '/') slash = p;
    }
    if (slash) *slash = '\0';

    char cmd[2048];
    snprintf(cmd, sizeof(cmd), "pythonw.exe \"%s\\..\\xeno_browser.py\" --desktop %s", exe_dir, lpCmd ? lpCmd : "");

    STARTUPINFOA si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    ZeroMemory(&pi, sizeof(pi));
    si.cb = sizeof(si);

    if (!CreateProcessA(NULL, cmd, NULL, NULL, FALSE, CREATE_NO_WINDOW, NULL, NULL, &si, &pi)) {
        snprintf(cmd, sizeof(cmd), "python.exe \"%s\\..\\xeno_browser.py\" --desktop %s", exe_dir, lpCmd ? lpCmd : "");
        if (!CreateProcessA(NULL, cmd, NULL, NULL, FALSE, CREATE_NO_WINDOW, NULL, NULL, &si, &pi)) {
            return 2;
        }
    }
    CloseHandle(pi.hProcess);
    CloseHandle(pi.hThread);
    return 0;
}
#else
#include <stdio.h>
int main(void) {
    printf("xeno_launcher is a Win32 native host; on Linux/macOS run: python3 xeno_browser.py --desktop\n");
    return 0;
}
#endif
