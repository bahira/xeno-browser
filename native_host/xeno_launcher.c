/* =========================================================================
 * native_host/xeno_launcher.c — Ultra-Light (<50 KB) Native Win32 Launcher
 *
 * Launches XENO-Browser v6.7+ in native WebView2 desktop mode with zero
 * PyInstaller unpack delay and zero black console window (-mwindows).
 *
 * Build (Windows MinGW):
 *   gcc -O2 -Wall -Wextra -Werror -mwindows -municode native_host/xeno_launcher.c -o dist/xeno-browser-lite.exe
 * ========================================================================= */
#ifdef _WIN32
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <wchar.h>

#define XENO_PATH_CAP 4096
#define XENO_CMD_CAP  8192

static void show_error(const wchar_t *msg) {
    MessageBoxW(NULL, msg, L"XENO-Browser Launcher", MB_OK | MB_ICONERROR);
}

static int tok_eq(const wchar_t *tok, size_t tok_len, const wchar_t *lit) {
    size_t i = 0u;
    while (i < tok_len && lit[i] != L'\0') {
        if (tok[i] != lit[i]) return 0;
        i++;
    }
    return (i == tok_len && lit[i] == L'\0');
}

static int is_value_flag(const wchar_t *tok, size_t tok_len) {
    return tok_eq(tok, tok_len, L"--host") ||
           tok_eq(tok, tok_len, L"--port") ||
           tok_eq(tok, tok_len, L"--xvm-budget-kb") ||
           tok_eq(tok, tok_len, L"--vault-path") ||
           tok_eq(tok, tok_len, L"--profile");
}

/* Scan lpCmdLine (already left-trimmed) for mode/help flags and the first bare positional token. */
static void analyze_cmdline(const wchar_t *args, int *has_mode_or_help, int *insert_ddash, size_t *pos_offset) {
    *has_mode_or_help = 0;
    *insert_ddash = 0;
    *pos_offset = 0u;

    size_t i = 0u;
    int expect_value = 0;
    while (args[i] != L'\0') {
        while (args[i] == L' ' || args[i] == L'\t') i++;
        if (args[i] == L'\0') break;

        size_t tok_start = i;
        wchar_t tok[256];
        size_t tlen = 0u;
        int quoted = 0;
        int in_quote = 0;
        while (args[i] != L'\0') {
            if (args[i] == L'"') {
                quoted = 1;
                in_quote = !in_quote;
                i++;
                continue;
            }
            if (!in_quote && (args[i] == L' ' || args[i] == L'\t')) {
                break;
            }
            if (tlen + 1u < sizeof(tok) / sizeof(tok[0])) {
                tok[tlen++] = args[i];
            }
            i++;
        }
        tok[tlen] = L'\0';

        if (expect_value) {
            expect_value = 0;
            continue;
        }
        if (!quoted && tok_eq(tok, tlen, L"--")) {
            break;
        }
        if (!quoted && (tok_eq(tok, tlen, L"--server") || tok_eq(tok, tlen, L"--desktop") ||
                        tok_eq(tok, tlen, L"-h") || tok_eq(tok, tlen, L"--help"))) {
            *has_mode_or_help = 1;
            *insert_ddash = 0;
            continue;
        }
        if (!quoted && is_value_flag(tok, tlen)) {
            *insert_ddash = 0;
            expect_value = 1;
            continue;
        }
        if (!quoted && tlen > 0u && tok[0] == L'-') {
            *insert_ddash = 0;
            continue;
        }
        /* First bare positional URL/path (e.g. https://... or "C:\file.html"). */
        if (!*insert_ddash) {
            *insert_ddash = 1;
            *pos_offset = tok_start;
        }
    }
}

static int try_launch_python(
    const wchar_t *exe_name,
    const wchar_t *script_path,
    const wchar_t *args,
    int has_mode_or_help,
    int insert_ddash,
    size_t pos_offset,
    STARTUPINFOW *si,
    PROCESS_INFORMATION *pi,
    int *cmd_overflow
) {
    *cmd_overflow = 0;
    wchar_t py_path[XENO_PATH_CAP];
    DWORD found = SearchPathW(NULL, exe_name, NULL, XENO_PATH_CAP, py_path, NULL);
    if (found == 0u || found >= XENO_PATH_CAP) {
        return 0;
    }

    wchar_t cmd[XENO_CMD_CAP];
    const wchar_t *mode_flag = has_mode_or_help ? L"" : L" --desktop";
    int cn;
    if (args[0] == L'\0') {
        cn = _snwprintf(cmd, XENO_CMD_CAP, L"\"%ls\" \"%ls\"%ls", py_path, script_path, mode_flag);
    } else if (insert_ddash) {
        if (pos_offset == 0u) {
            cn = _snwprintf(cmd, XENO_CMD_CAP, L"\"%ls\" \"%ls\"%ls -- %ls", py_path, script_path, mode_flag, args);
        } else {
            cn = _snwprintf(
                cmd,
                XENO_CMD_CAP,
                L"\"%ls\" \"%ls\"%ls %.*ls-- %ls",
                py_path,
                script_path,
                mode_flag,
                (int)pos_offset,
                args,
                args + pos_offset
            );
        }
    } else {
        cn = _snwprintf(cmd, XENO_CMD_CAP, L"\"%ls\" \"%ls\"%ls %ls", py_path, script_path, mode_flag, args);
    }
    if (cn < 0 || cn >= XENO_CMD_CAP) {
        *cmd_overflow = 1;
        return 0;
    }

    ZeroMemory(pi, sizeof(*pi));
    return CreateProcessW(py_path, cmd, NULL, NULL, FALSE, CREATE_NO_WINDOW, NULL, NULL, si, pi) != 0;
}

int WINAPI wWinMain(HINSTANCE hInst, HINSTANCE hPrev, LPWSTR lpCmdLine, int nShow) {
    (void)hInst;
    (void)hPrev;
    (void)nShow;

    wchar_t exe_dir[XENO_PATH_CAP];
    DWORD n = GetModuleFileNameW(NULL, exe_dir, XENO_PATH_CAP);
    if (n == 0u || n >= XENO_PATH_CAP) {
        show_error(L"Failed to resolve launcher executable path.");
        return 1;
    }

    wchar_t *slash = NULL;
    for (wchar_t *p = exe_dir; *p != L'\0'; p++) {
        if (*p == L'\\' || *p == L'/') slash = p;
    }
    if (slash) {
        *slash = L'\0';
    }

    wchar_t script_path[XENO_PATH_CAP];
    int sn = _snwprintf(script_path, XENO_PATH_CAP, L"%ls\\..\\xeno_browser.py", exe_dir);
    if (sn < 0 || sn >= XENO_PATH_CAP) {
        show_error(L"Resolved path to xeno_browser.py is too long.");
        return 1;
    }

    DWORD attrs = GetFileAttributesW(script_path);
    if (attrs == INVALID_FILE_ATTRIBUTES || (attrs & FILE_ATTRIBUTE_DIRECTORY) != 0u) {
        wchar_t err[XENO_PATH_CAP + 128];
        _snwprintf(err, XENO_PATH_CAP + 128, L"Could not locate xeno_browser.py at:\n%ls", script_path);
        err[XENO_PATH_CAP + 127] = L'\0';
        show_error(err);
        return 1;
    }

    const wchar_t *args = (lpCmdLine != NULL) ? lpCmdLine : L"";
    while (*args == L' ' || *args == L'\t') args++;
    if (wcslen(args) >= XENO_CMD_CAP) {
        show_error(L"Launch command line exceeds supported buffer size.");
        return 1;
    }

    int has_mode_or_help = 0;
    int insert_ddash = 0;
    size_t pos_offset = 0u;
    analyze_cmdline(args, &has_mode_or_help, &insert_ddash, &pos_offset);

    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    ZeroMemory(&pi, sizeof(pi));
    si.cb = sizeof(si);

    int cmd_overflow = 0;
    if (!try_launch_python(L"pythonw.exe", script_path, args, has_mode_or_help, insert_ddash, pos_offset, &si, &pi, &cmd_overflow)) {
        if (cmd_overflow) {
            show_error(L"Launch command line exceeds supported buffer size.");
            return 1;
        }
        if (!try_launch_python(L"python.exe", script_path, args, has_mode_or_help, insert_ddash, pos_offset, &si, &pi, &cmd_overflow)) {
            if (cmd_overflow) {
                show_error(L"Fallback launch command line exceeds supported buffer size.");
                return 1;
            }
            show_error(L"Failed to launch pythonw.exe or python.exe. Ensure Python 3 is installed and on PATH.");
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
