#pragma once
#include <windowsx.h>
#include <atomic>
#include <future>
#include <mutex>
#include "bus.h"
#include "editor.h"

// Messages stay on the UI thread. Only the VM owner translates them into game calls.
class Desktop {
public:
    enum Kind { Down, Move, Up, Wheel, CancelWheel, Back, Capture, Edit };
    struct Input {
        Kind kind;
        float x = 0, y = 0;
        int64_t delta = 0; // Signed Win32 units, including sub-detent reports.
        using Clock = chrono::steady_clock;
        static constexpr auto wheelGap = chrono::milliseconds(180);
        Clock::time_point first{}, received{};
        shared_ptr<WindowsEditor::Event> edit;

        // Coalesce amounts, never the first pointer position of a gesture.
        // Use UI arrival times so a stalled render cannot split a gesture.
        void prependWheel(const Input& prior) {
            if (prior.received != Clock::time_point{} && first - prior.received <= wheelGap) {
                first = prior.first;
                x = prior.x;
                y = prior.y;
            }
            delta += prior.delta;
        }
    };
    HWND hwnd{};
    atomic_bool quit{false}, minimized{false};
    atomic_uint viewpoint{0};

private:
    mutex lock;
    deque<Input> pending;
    thread ui;
    WindowsEditor editor;
    optional<WindowsEditor::Command> editCommand;
    bool visible = false, full = false, drag = false;
    u32 w = 0, h = 0;
    wstring title;
    void push(Input item) {
        scoped_lock guard(lock);
        if (item.kind == Edit && item.edit->action == WindowsEditor::Change && !pending.empty() &&
            pending.back().kind == Edit && pending.back().edit->action == WindowsEditor::Change &&
            item.edit->session == pending.back().edit->session) {
            pending.back() = move(item);
            return;
        }
        if (!pending.empty() && item.kind == pending.back().kind &&
            (item.kind == Move || item.kind == Wheel)) {
            if (item.kind == Wheel) item.prependWheel(pending.back());
            pending.back() = item;
        } else if (pending.size() < 256 || item.kind == Up || item.kind == CancelWheel || item.kind == Edit)
            pending.push_back(move(item));
    }
    void sizeToMonitor(HWND window, bool fullscreen) {
        full = fullscreen;
        MONITORINFO m{sizeof(m)};
        GetMonitorInfoW(MonitorFromWindow(window, MONITOR_DEFAULTTOPRIMARY), &m);
        const RECT area = full ? m.rcMonitor : m.rcWork;
        DWORD style = full ? WS_POPUP : WS_OVERLAPPED | WS_SYSMENU | WS_CAPTION | WS_MINIMIZEBOX;
        style |= WS_CLIPCHILDREN;
        if (IsWindowVisible(window)) style |= WS_VISIBLE;
        SetWindowLongPtrW(window, GWL_STYLE, style);
        RECT border{};
        AdjustWindowRect(&border, style, FALSE);
        int dw = border.right - border.left, dh = border.bottom - border.top;
        int aw = area.right - area.left, ah = area.bottom - area.top;
        double fit = min(double(aw - dw) / w, double(ah - dh) / h);
        if (!full) fit = min(1., fit * .94);
        int cw = int(w * fit) + dw, ch = int(h * fit) + dh;
        SetWindowPos(window, HWND_NOTOPMOST, area.left + (aw - cw) / 2, area.top + (ah - ch) / 2, cw, ch,
                     SWP_NOACTIVATE | SWP_FRAMECHANGED);
    }
    LRESULT events(HWND window, UINT msg, WPARAM param, LPARAM data) {
        switch (msg) {
        case WM_CLOSE:
            quit = true;
            ShowWindow(window, SW_HIDE);
            return 0;
        case WM_APP + 1:
            DestroyWindow(window);
            return 0;
        case WM_APP + 2: {
            optional<WindowsEditor::Command> command;
            {
                scoped_lock guard(lock);
                command = exchange(editCommand, nullopt);
            }
            return command && editor.apply(window, *command, [this](WindowsEditor::Event event) {
                Input item{Edit};
                item.edit = make_shared<WindowsEditor::Event>(move(event));
                push(move(item));
            });
        }
        case WM_COMMAND:
            if (HIWORD(param) == EN_CHANGE) editor.onChange(reinterpret_cast<HWND>(data));
            break;
        case WM_SETFOCUS:
            editor.focus();
            break;
        case WM_DESTROY:
            PostQuitMessage(0);
            return 0;
        case WM_SIZE:
            minimized = param == SIZE_MINIMIZED;
            if (minimized)
                push({CancelWheel});
            else
                editor.layout(window);
            break;
        case WM_KILLFOCUS:
            push({CancelWheel});
            break;
        case WM_SYSKEYDOWN:
            if (param != VK_F10 || (data & (1 << 29))) break;
            [[fallthrough]];
        case WM_KEYDOWN:
            if (data & (1 << 30)) return 0;
            if (param >= VK_F1 && param <= VK_F5) {
                viewpoint = u32(param - VK_F1) + 1;
                return 0;
            }
            if (param == VK_F11) {
                sizeToMonitor(window, !full);
                return 0;
            }
            if (param == VK_ESCAPE) {
                push({Back});
                return 0;
            }
            if (param == VK_F10) {
                push({Capture});
                return 0;
            }
            break;
        case WM_MOUSEMOVE:
        case WM_LBUTTONDOWN:
        case WM_LBUTTONUP:
        case WM_MOUSEWHEEL:
        case WM_CAPTURECHANGED: {
            if (msg == WM_MOUSEMOVE && !drag) return 0;
            if ((msg == WM_LBUTTONUP || msg == WM_CAPTURECHANGED) && !drag) return 0;
            if (msg == WM_MOUSEWHEEL && drag) return 0;
            POINT p{GET_X_LPARAM(data), GET_Y_LPARAM(data)};
            if (msg == WM_CAPTURECHANGED) GetCursorPos(&p);
            if (msg == WM_CAPTURECHANGED || msg == WM_MOUSEWHEEL) ScreenToClient(window, &p);
            RECT r{};
            GetClientRect(window, &r);
            if (!r.right || !r.bottom) return 0;
            float x = clamp(float(p.x) * float(w) / float(r.right), 0.f, float(w - 1));
            float y = clamp(float(p.y) * float(h) / float(r.bottom), 0.f, float(h - 1));
            if (msg == WM_LBUTTONDOWN) {
                drag = true;
                SetCapture(window);
                push({Down, x, y});
            } else if (msg == WM_MOUSEMOVE)
                push({Move, x, y});
            else if (msg == WM_MOUSEWHEEL) {
                const auto received = Input::Clock::now();
                push({Wheel, x, y, GET_WHEEL_DELTA_WPARAM(param), received, received});
            } else {
                drag = false;
                push({Up, x, y});
                if (GetCapture() == window) ReleaseCapture();
            }
            return 0;
        }
        }
        return DefWindowProcW(window, msg, param, data);
    }
    static LRESULT CALLBACK procedure(HWND w, UINT m, WPARAM p, LPARAM l) {
        if (m == WM_NCCREATE)
            SetWindowLongPtrW(w, GWLP_USERDATA,
                              reinterpret_cast<LONG_PTR>(reinterpret_cast<CREATESTRUCTW*>(l)->lpCreateParams));
        auto* self = reinterpret_cast<Desktop*>(GetWindowLongPtrW(w, GWLP_USERDATA));
        if (self) return self->events(w, m, p, l);
        return DefWindowProcW(w, m, p, l);
    }

public:
    // Query the monitor selected by sizeToMonitor. No display-mode change.
    u32 refreshRate() const {
        MONITORINFOEXW info{};
        info.cbSize = sizeof(info);
        DEVMODEW mode{};
        mode.dmSize = sizeof(mode);
        if (hwnd && GetMonitorInfoW(MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST), &info) &&
            EnumDisplaySettingsW(info.szDevice, ENUM_CURRENT_SETTINGS, &mode) &&
            (mode.dmFields & DM_DISPLAYFREQUENCY) && mode.dmDisplayFrequency > 1)
            return min<u32>(240, mode.dmDisplayFrequency);
        return 60;
    }
    void edit(WindowsEditor::Command command) {
        if (!hwnd) return;
        // Synchronous so that a second guest write cannot overtake the first.
        // The UI is free to enqueue input while the VM waits.
        {
            scoped_lock guard(lock);
            editCommand = move(command);
        }
        check(SendMessageW(hwnd, WM_APP + 2, 0, 0) != 0 || quit, "Windows text input");
    }
    deque<Input> drain() {
        scoped_lock guard(lock);
        deque<Input> out;
        out.swap(pending);
        return out;
    }
    void open(u32 width, u32 height, bool show, bool fullscreen, bool player, bool persistent) {
        title = L"Megapolis 4.07  ·  Win64 / ARMv7  ·  ";
        title += player ? L"正式存档" : persistent ? L"隔离读写测试" : L"隔离预览";
        w = width;
        h = height;
        visible = show;
        promise<HWND> start;
        auto ready = start.get_future();
        ui = thread([this, fullscreen, task = move(start)]() mutable {
            SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
            WNDCLASSW wc{};
            wc.hInstance = GetModuleHandleW(nullptr);
            wc.lpszClassName = L"WinA32CityHost";
            wc.lpfnWndProc = procedure;
            wc.hCursor = LoadCursorW(nullptr, MAKEINTRESOURCEW(32512));
            wc.hbrBackground = static_cast<HBRUSH>(GetStockObject(BLACK_BRUSH));
            if (!RegisterClassW(&wc)) {
                task.set_value(nullptr);
                return;
            }
            auto window = CreateWindowExW(0, wc.lpszClassName, title.c_str(), WS_POPUP, CW_USEDEFAULT, 0, w, h,
                                          nullptr, nullptr, wc.hInstance, this);
            if (!window) {
                task.set_value(nullptr);
                return;
            }
            sizeToMonitor(window, fullscreen);
            if (visible) ShowWindow(window, SW_SHOW);
            task.set_value(window);
            MSG msg{};
            while (GetMessageW(&msg, nullptr, 0, 0) > 0) {
                TranslateMessage(&msg);
                DispatchMessageW(&msg);
            }
            quit = true;
        });
        hwnd = ready.get();
        check(hwnd != nullptr, "create Win32 window");
    }
    ~Desktop() {
        if (hwnd) PostMessageW(hwnd, WM_APP + 1, 0, 0);
        if (ui.joinable()) ui.join();
    }
};
