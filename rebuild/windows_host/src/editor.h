#pragma once
#include <commctrl.h>
#include <functional>
#include "bus.h"

// The control, caret and IME belong to the window thread. Messages crossing
// the thread boundary carry copies, never guest memory or JNI references.
class WindowsEditor {
public:
    enum Action { Show, Change, Enter, Hide };
    struct Event {
        Action action;
        u32 session;
        u16string text;
        u32 caret{}, revision{};
    };
    struct Command {
        Action action;
        u32 session;
        u16string text;
        u32 caret = UINT32_MAX, revision = 0;
        u16string hint;
        u32 mode{};
    };

private:
    HWND edit{};
    HFONT font{};
    function<void(Event)> notify;
    u32 session{}, mode{}, revision{}, caret{};
    u16string text;
    bool writing{}, composing{};

    bool allowed(wchar_t c) const {
        if (mode & 1) return (c < 128 && (iswalnum(c) || wcschr(L"@_-.+", c)));
        WORD flags{};
        GetStringTypeW(CT_CTYPE1, &c, 1, &flags);
        return (flags & ((mode & 2) ? C1_ALPHA | C1_DIGIT : C1_DIGIT)) != 0;
    }
    void write(u16string value, u32 pos) {
        writing = true;
        text = move(value);
        caret = min(pos, u32(text.size()));
        SetWindowTextW(edit, reinterpret_cast<LPCWSTR>(text.c_str()));
        SendMessageW(edit, EM_SETSEL, caret, caret);
        SendMessageW(edit, EM_SCROLLCARET, 0, 0);
        writing = false;
    }
    void changed() {
        if (!session || writing || composing) return;
        DWORD start{}, end{};
        SendMessageW(edit, EM_GETSEL, WPARAM(&start), LPARAM(&end));
        const auto length = GetWindowTextLengthW(edit);
        u16string value(size_t(length) + 1, 0);
        value.resize(GetWindowTextW(edit, reinterpret_cast<LPWSTR>(value.data()), length + 1));
        // A non-BMP WM_CHAR can arrive as two UTF-16 messages, also mid-string.
        if (end && end <= value.size() && IS_HIGH_SURROGATE(value[end - 1])) return;
        if (value == text && (start != end || end == caret)) return;
        if ((mode & 7) && !all_of(value.begin(), value.end(), [&](wchar_t c) { return allowed(c); })) {
            write(text, caret);
            return;
        }
        text = move(value);
        caret = min(u32(end), u32(text.size()));
        notify({Change, session, text, caret, ++revision});
    }
    void finish(Action action) {
        if (!session) return;
        const auto id = exchange(session, 0);
        if (GetFocus() == edit) SetFocus(GetParent(edit));
        ShowWindow(edit, SW_HIDE);
        composing = false;
        write({}, 0);
        notify({action, id});
    }
    LRESULT message(UINT msg, WPARAM key, LPARAM data) {
        if (msg == WM_IME_STARTCOMPOSITION) composing = true;
        if (msg == WM_KEYDOWN && session && !composing && (key == VK_RETURN || key == VK_ESCAPE)) {
            changed();
            finish(key == VK_RETURN ? Enter : Hide);
            return 0;
        }
        if (msg == WM_KEYDOWN && !composing && (key == VK_F11 || key == VK_F10))
            return SendMessageW(GetParent(edit), msg, key, data);
        if (msg == WM_CHAR && !composing) {
            if (key == VK_RETURN || key == VK_ESCAPE) return 0;
            if (key == 1) return SendMessageW(edit, EM_SETSEL, 0, -1); // Ctrl+A
        }
        auto result = DefSubclassProc(edit, msg, key, data);
        if (msg == WM_IME_ENDCOMPOSITION) composing = false;
        // EN_CHANGE covers text edits. A collapsed selection can move without
        // changing the string. Publish the final caret after the edit handled it.
        if (msg == WM_KEYDOWN || msg == WM_LBUTTONUP || msg == EM_SETSEL || msg == WM_IME_ENDCOMPOSITION)
            changed();
        return result;
    }
    static LRESULT CALLBACK procedure(HWND, UINT msg, WPARAM key, LPARAM data, UINT_PTR, DWORD_PTR ref) {
        return reinterpret_cast<WindowsEditor*>(ref)->message(msg, key, data);
    }

public:
    ~WindowsEditor() {
        if (font) DeleteObject(font);
    }
    void layout(HWND parent) {
        if (!session || IsIconic(parent)) return;
        RECT rect{};
        GetClientRect(parent, &rect);
        const auto dpi = GetDpiForWindow(parent);
        auto dip = [dpi](int n) { return MulDiv(n, dpi, 96); };
        const int width = min(int(rect.right) * 3 / 4, dip(540)), height = dip(34);
        MoveWindow(edit, (rect.right - width) / 2, rect.bottom - height - dip(16), width, height, TRUE);
    }
    void focus() {
        if (session) SetFocus(edit);
    }
    void onChange(HWND source) {
        if (source == edit) changed();
    }
    bool apply(HWND parent, const Command& command, function<void(Event)> sink) {
        if (command.action == Show) {
            if (!edit) {
                edit = CreateWindowExW(WS_EX_CLIENTEDGE, L"EDIT", L"", WS_CHILD | ES_AUTOHSCROLL, 0, 0, 0, 0,
                                       parent, nullptr, GetModuleHandleW(nullptr), nullptr);
                if (!edit || !SetWindowSubclass(edit, procedure, 1, DWORD_PTR(this))) return false;
                font = CreateFontW(-MulDiv(19, GetDpiForWindow(parent), 96), 0, 0, 0, FW_NORMAL, FALSE, FALSE,
                                   FALSE, DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS,
                                   CLEARTYPE_QUALITY, DEFAULT_PITCH, L"Microsoft YaHei UI");
                SendMessageW(edit, WM_SETFONT, WPARAM(font), FALSE);
                SendMessageW(edit, EM_SETMARGINS, EC_LEFTMARGIN | EC_RIGHTMARGIN, MAKELPARAM(8, 8));
                notify = move(sink);
            }
            session = command.session;
            mode = command.mode;
            revision = 0;
            composing = false;
            SendMessageW(edit, EM_SETPASSWORDCHAR, (mode & 8) ? L'●' : 0, 0);
            SendMessageW(edit, EM_SETCUEBANNER, TRUE, LPARAM(command.hint.c_str()));
            write(command.text, command.caret);
            layout(parent);
            ShowWindow(edit, SW_SHOWNOACTIVATE);
            if (GetFocus() == parent) focus();
            notify({Show, session});
        } else if (session && session == command.session) {
            if (command.action == Hide)
                finish(Hide);
            else if (!command.revision || (command.revision == revision && !composing))
                write(command.text, command.caret);
        }
        return true;
    }
};
