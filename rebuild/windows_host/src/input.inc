// Map only actual pointer events to the original single-finger JNI path.
template <class Invoke> static void motion(Desktop::Input event, u32 height, Invoke invoke) {
    if (event.kind == Desktop::Down)
        invoke("nativeMotionDown", {1});
    else if (event.kind == Desktop::Move)
        invoke("nativeMotionMove");
    else if (event.kind == Desktop::Up)
        invoke("nativeMotionUp");
    else
        return;
    invoke("nativeMotionAppendPoint",
           {0, bit_cast<u32>(event.x), bit_cast<u32>(float(height) - 1.f - event.y)});
    invoke("nativeMotionSend");
}

void Machine::sendMotion(Desktop::Input event) {
    wheel.cancel();
    motion(event, opt.height, [&](const char* name, vector<u32> args = {}) { invoke(name, move(args)); });
}

void Machine::updateWheel(Desktop::Input event) {
    if (!event.delta && !wheel.active()) return;
    if (desktop.quit || desktop.minimized) {
        wheel.cancel();
        return;
    }
    const auto begin = WheelZoom::Clock::now();
    if (workerCore && workerCore->id) collectWorker(true);
    const auto c = CityCamera::read(bus, imageBase);
    const auto step = wheel.advance(c, event, opt.width, opt.height, begin);
    auto result = c;
    if (step.zoom) {
        const auto before = runs;
        stage = "cityCamera";
        callMain(CityCamera::commit,
                 {c.view, bit_cast<u32>(step.zoom), bit_cast<u32>(step.x), bit_cast<u32>(step.y)});
        if (opt.metrics) dispatches.camera += runs - before;
        result = CityCamera::read(bus, imageBase);
        wheel.last = result;
    }
    if (opt.metrics) {
        const auto us = chrono::duration_cast<chrono::microseconds>(WheelZoom::Clock::now() - begin).count();
        costs.wheel << costs.frames + 1 << ',' << event.delta << ',' << bool(c.view) << ',' << wheel.ax << ','
                    << wheel.ay << ',' << c.zoom << ',' << c.x << ',' << c.y << ',' << step.zoom << ','
                    << result.zoom << ',' << result.x << ',' << result.y << ',' << us << '\n';
    }
}

// PlatformUI takes a jlong editor ID in r2:r3. Text and the visual cursor
// follow it on the ARM stack. All calls run between guest entries.
void Machine::dispatchEdit(const WindowsEditor::Event& event) {
    if (!keyboard.active || event.session != keyboard.session) return;
    if (event.action == WindowsEditor::Show) {
        invoke("PlatformUI.nativeOnSoftKeyboardShown", {1, 0});
    } else if (event.action == WindowsEditor::Change) {
        auto length = [&](const u16string& s) {
            return invoke("PlatformUI.nativeVisualLength", {java.str(s)});
        };
        auto value = event.text;
        const u32 total = keyboard.maxLength ? length(value) : 0;
        const bool clipped = total > keyboard.maxLength;
        if (clipped) {
            invoke("PlatformUI.nativeVisualTruncation", {java.str(value), keyboard.maxLength}, false, &value);
            desktop.edit({WindowsEditor::Change, event.session, value, event.caret, event.revision});
        }
        const u32 position = keyboard.maxLength && !clipped && event.caret == value.size()
                                 ? total
                                 : length(value.substr(0, event.caret));
        invoke("PlatformUI.nativeOnEditorTextChange", {1, 0, java.str(value), position});
    } else {
        keyboard.active = false;
        if (event.action == WindowsEditor::Enter) invoke("PlatformUI.nativeOnEditorEnterPressed", {1, 0});
        invoke("PlatformUI.nativeOnSoftKeyboardHide", {1, 0});
    }
}

void Machine::dispatchInput() {
    if (auto key = desktop.viewpoint.exchange(0); key && opt.ta) {
        wheel.cancel();
        ofstream out("view.tmp");
        out << controlId << " " << GetTickCount64() << " " << key;
        out.close();
        if (!MoveFileExW(L"view.tmp", L"view-request", MOVEFILE_REPLACE_EXISTING))
            fprintf(stderr, "view key not delivered: %lu\n", GetLastError());
    }
    Desktop::Input pending{Desktop::Wheel};
    for (auto event : desktop.drain()) {
        if (event.kind == Desktop::Capture) {
            requestedCapture = true;
        } else if (event.kind == Desktop::Wheel) {
            event.prependWheel(pending);
            pending = event;
        } else {
            pending = {Desktop::Wheel};
            wheel.cancel();
            if (event.kind == Desktop::Edit)
                dispatchEdit(*event.edit);
            else if (event.kind == Desktop::Back)
                invoke("nativeOnBackPressed");
            else if (event.kind != Desktop::CancelWheel)
                sendMotion(event);
        }
    }
    updateWheel(pending);
}

// Opt-in test session: the CLI uses the game's own TA commands for all
// navigation. Only screenshot, one HUD tap and session close are handled here.
void Machine::startControl() {
    check(network.taPort != 0, "guest TA not listening");
    controlId = (u64(GetCurrentProcessId()) << 32) | u32(GetTickCount64());
    ofstream out("control.tmp");
    out << "{\"version\":2,\"id\":" << controlId << ",\"pid\":" << GetCurrentProcessId()
        << ",\"port\":" << network.taPort << ",\"width\":" << opt.width << ",\"height\":" << opt.height << "}";
    out.close();
    check(out.good() && MoveFileExW(L"control.tmp", L"control.json", MOVEFILE_REPLACE_EXISTING),
          "write TA session");
}
string Machine::checkControl() {
    if (GetFileAttributesW(L"request") == INVALID_FILE_ATTRIBUTES) return {};
    ifstream file("request");
    u64 id{}, seq{};
    string op;
    int x = 0, y = 0;
    if (!(file >> id >> seq >> op >> x >> y) || controlId != id || seq == lastRequest) return {};
    file.close();
    if (op == "tap") {
        check(x >= 0 && u32(x) < opt.width && y >= 0 && u32(y) < opt.height, "tap outside screen");
        sendMotion({Desktop::Down, float(x), float(y)});
        sendMotion({Desktop::Up, float(x), float(y)});
    } else if (op != "shot" && op != "stop")
        return {};
    lastRequest = seq;
    return op;
}
void Machine::controlAck(const string& op) {
    ofstream out("ack.tmp");
    out << controlId << " " << lastRequest << " " << op;
    out.close();
    // A reader can lock an existing file against replacement on Windows.
    // One acknowledgement per sequence removes the race. A lost test command
    // must never terminate a running city or break the shutdown sequence.
    const auto dest = L"ack-" + to_wstring(lastRequest);
    if (!out.good() || !MoveFileExW(L"ack.tmp", dest.c_str(), 0))
        fprintf(stderr, "TA_ACK_ERROR request=%llu error=%lu\n", lastRequest, GetLastError());
}

// Long guest parse passes may take seconds before the next render. Stop can
// be acknowledged at any dispatch boundary, but input must wait for a frame.
void Machine::checkStop() {
    if (GetFileAttributesW(L"request") == INVALID_FILE_ATTRIBUTES) return;
    u64 id{}, seq{};
    string op;
    ifstream f("request");
    if ((f >> id >> seq >> op) && id == controlId && seq != lastRequest && op == "stop") {
        f.close();
        lastRequest = seq;
        controlAck(op);
        desktop.quit = true;
        if (!opt.persistent || !canFinish) throw UserClose{};
    }
}
