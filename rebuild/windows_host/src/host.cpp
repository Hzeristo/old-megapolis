// Guest imports and JNI exits are serviced on the owner outside Run().
#include "machine.h"
#include <sstream>
#include "loader.inc"
#include "onload.inc"
#include "threads.inc"
#include "imports.inc"
#include "jni.inc"
#include "files.inc"
#include "network.inc"
#include "bionic.inc"
#include "graphics.inc"
#include "sprite_dispatch.inc"
#include "texture.inc"
#include "input.inc"
#include "startup.inc"
#include "spatial_checks.inc"
#include "pipeline_checks.inc"
#include "checks.inc"
#include "graphics_checks.inc"

int main(int argc, char** argv) {
    _setmode(_fileno(stdout), _O_BINARY);
    setvbuf(stdout, nullptr, _IONBF, 0);
    try {
        check(argc == 3,
              "usage: city_host guest.bin --test|--test-pixels|--test-spatial|--test-graphics|--run");
        Machine m(argv[1], string_view(argv[2]) == "--test" ||
                               GetEnvironmentVariableW(L"CITY_SECOND_CORE", nullptr, 0) != 0);
        try {
            if (string(argv[2]) == "--test-graphics")
                testGraphics(m);
            else if (string(argv[2]) == "--test-spatial")
                compareSceneLoop(m);
            else if (string(argv[2]) == "--test-pixels")
                comparePixelLoops(m);
            else if (string(argv[2]) == "--test") {
                m.synthetic();
                testServices(m);
            } else {
                check(string(argv[2]) == "--run", "invalid command");
                m.boot();
            }
        } catch (...) {
            auto& regs = m.cpu.Regs();
            fprintf(stderr,
                    "stop stage=%s slot=%u entry=%08x depth=%zu pc=%08x lr=%08x sp=%08x fault=%08x exc=%u "
                    "last=%s caller=%08x\n",
                    m.stage.c_str(), m.slot, m.current, m.suspended.size(), regs[15], regs[14], regs[13],
                    m.bus.address, m.bus.errors, m.lastImport, m.lastLR);
            for (int i = 0; i < 12; i += 4)
                fprintf(stderr, "  r%d..%d %08x %08x %08x %08x\n", i, i + 3, regs[i], regs[i + 1], regs[i + 2],
                        regs[i + 3]);
            throw;
        }
        return 0;
    } catch (const exception& e) {
        fprintf(stderr, "FAIL %s\n", e.what());
        return 1;
    }
}
