#pragma once
#include <EGL/egl.h>
#include <GLES2/gl2.h>
#include <wincodec.h>
#include <wrl/client.h>
#include "bus.h"
#include "index_buffer.h"

#define EGLFN(fn) get<decltype(&::fn)>(egl, #fn)
#define GLFN(fn) get<decltype(&::fn)>(gles, #fn)
// One Angle instance per host process. Cache the typed entry point at each call site.
#define GLES(fn)                                                                                               \
    ([&] {                                                                                                     \
        static const auto entry = gl.proc<decltype(&::fn)>(#fn);                                               \
        return entry;                                                                                          \
    }())

class Angle {
    HMODULE egl{}, gles{};
    EGLDisplay display = EGL_NO_DISPLAY;
    EGLContext context = EGL_NO_CONTEXT;
    EGLSurface surface = EGL_NO_SURFACE;
    bool initialized = false, com = false;
    map<string, FARPROC> procedures;
    struct Vertex {
        bool enabled = false;
        u32 size = 4, type = GL_FLOAT, norm = 0, stride = 0, pointer = 0, vbo = 0;
    };

public:
    array<Vertex, 32> attribs;
    u32 vbo = 0, ibo = 0, pack = 4, unpack = 4, width = 0, height = 0;
    static constexpr GLint ETC1 = 0x8D64, ETC2_RGB8 = 0x9274;
    bool etc1ViaEtc2 = false;
    vector<GLint> compressed;
    u64 draws = 0, uploads = 0, etcUploads = 0;
    using Storage2D = void(GL_APIENTRY*)(GLenum, GLsizei, GLenum, GLsizei, GLsizei);
    Storage2D storage2D{};
    using GenArrays = void(GL_APIENTRY*)(GLsizei, GLuint*);
    using DeleteArrays = void(GL_APIENTRY*)(GLsizei, const GLuint*);
    using BindArray = void(GL_APIENTRY*)(GLuint);
    GenArrays genArrays{};
    DeleteArrays deleteArrays{};
    BindArray bindArray{};
    map<u32, u32> strings;
    map<u32, IndexBuffer> indices;
    IndexBuffer::Stats indexStats;
    bool cacheIndices = true;
    IndexRange indexRange(u32 offset, u32 count, u32 stride) {
        auto it = indices.find(ibo);
        if (it == indices.end()) return {};
        return it->second.range(offset, count, stride, indexStats, cacheIndices);
    }

    template <typename Fn> Fn get(HMODULE lib, const char* name) {
        check(lib != nullptr, "no EGL context");
        auto [it, added] = procedures.try_emplace(name);
        if (added) {
            it->second = GetProcAddress(lib, name);
            check(it->second != nullptr, string("ANGLE export not found: ") + name);
        }
        return bit_cast<Fn>(it->second);
    }
    template <typename Fn> Fn proc(const char* name) { return get<Fn>(gles, name); }
    void open(u32 w, u32 h, HWND window) {
        width = w;
        height = h;
        wstring dir = CITY_ANGLE_ROOT;
        replace(dir.begin(), dir.end(), L'/', L'\\');
        const DWORD flags = LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32;
        gles = LoadLibraryExW((dir + L"libGLESv2.dll").c_str(), nullptr, flags);
        egl = LoadLibraryExW((dir + L"libEGL.dll").c_str(), nullptr, flags);
        check(egl && gles, "cannot load ANGLE in Android SDK");
        display = EGLFN(eglGetDisplay)(EGL_DEFAULT_DISPLAY);
        EGLint major = 0, minor = 0;
        check(display && EGLFN(eglInitialize)(display, &major, &minor), "eglInitialize");
        initialized = true;
        const EGLint attrs[] = {EGL_SURFACE_TYPE,
                                window ? EGL_WINDOW_BIT : EGL_PBUFFER_BIT,
                                EGL_RENDERABLE_TYPE,
                                EGL_OPENGL_ES2_BIT,
                                EGL_RED_SIZE,
                                8,
                                EGL_GREEN_SIZE,
                                8,
                                EGL_BLUE_SIZE,
                                8,
                                EGL_ALPHA_SIZE,
                                8,
                                EGL_DEPTH_SIZE,
                                16,
                                EGL_STENCIL_SIZE,
                                8,
                                EGL_NONE};
        EGLConfig conf;
        EGLint n = 0;
        check(EGLFN(eglChooseConfig)(display, attrs, &conf, 1, &n) && n, "eglChooseConfig");
        const EGLint surfaceAttrs[] = {EGL_WIDTH, EGLint(w), EGL_HEIGHT, EGLint(h), EGL_NONE};
        if (window) {
            const auto extensions = EGLFN(eglQueryString)(display, EGL_EXTENSIONS);
            check(extensions && strstr(extensions, "EGL_ANGLE_window_fixed_size"),
                  "ANGLE fixed surface support");
            constexpr int fixed = 0x3201;
            const EGLint windowAttrs[] = {fixed,      EGL_TRUE,  EGL_WIDTH, EGLint(w),
                                          EGL_HEIGHT, EGLint(h), EGL_NONE};
            surface = EGLFN(eglCreateWindowSurface)(display, conf, window, windowAttrs);
        } else
            surface = EGLFN(eglCreatePbufferSurface)(display, conf, surfaceAttrs);
        check(surface != EGL_NO_SURFACE, "eglCreateSurface");
        EGLint rw{}, rh{};
        EGLFN(eglQuerySurface)(display, surface, EGL_WIDTH, &rw);
        EGLFN(eglQuerySurface)(display, surface, EGL_HEIGHT, &rh);
        check(rw == int(w) && rh == int(h), "EGL framebuffer dimensions");
        const EGLint contextAttrs[] = {EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE};
        context = EGLFN(eglCreateContext)(display, conf, EGL_NO_CONTEXT, contextAttrs);
        check(context && EGLFN(eglMakeCurrent)(display, surface, surface, context), "eglMakeCurrent");
        if (window) check(EGLFN(eglSwapInterval)(display, 0) == EGL_TRUE, "window swap interval");
        const char* version = reinterpret_cast<const char*>(GLFN(glGetString)(GL_VERSION));
        if (version && strstr(version, "OpenGL ES 3.")) {
            storage2D = bit_cast<Storage2D>(GetProcAddress(gles, "glTexStorage2D"));
            genArrays = bit_cast<GenArrays>(GetProcAddress(gles, "glGenVertexArrays"));
            deleteArrays = bit_cast<DeleteArrays>(GetProcAddress(gles, "glDeleteVertexArrays"));
            bindArray = bit_cast<BindArray>(GetProcAddress(gles, "glBindVertexArray"));
        }
        GLint num = 0;
        GLFN(glGetIntegerv)(GL_NUM_COMPRESSED_TEXTURE_FORMATS, &num);
        check(num >= 0 && num <= 4096, "driver compressed format count");
        compressed.resize(num);
        if (num) GLFN(glGetIntegerv)(GL_COMPRESSED_TEXTURE_FORMATS, compressed.data());
        auto has = [&](GLint fmt) {
            return find(compressed.begin(), compressed.end(), fmt) != compressed.end();
        };
        // GLES 3.1 section 8.7: ETC2 RGB8 can decode ETC1 bitstreams unchanged.
        etc1ViaEtc2 = !has(ETC1) && has(ETC2_RGB8);
        if (etc1ViaEtc2) compressed.push_back(ETC1);
        printf("texture ETC1=%s\n", etc1ViaEtc2 ? "ETC2 RGB8" : has(ETC1) ? "native" : "unavailable");
        printf("EGL %d.%d %ux%u %s %s\n", major, minor, w, h, GLFN(glGetString)(GL_VERSION),
               GLFN(glGetString)(GL_RENDERER));
    }
    void present() { check(EGLFN(eglSwapBuffers)(display, surface) != EGL_FALSE, "eglSwapBuffers"); }
    ~Angle() {
        if (initialized) {
            if (auto fn = GetProcAddress(egl, "eglMakeCurrent"))
                bit_cast<decltype(&eglMakeCurrent)>(fn)(display, nullptr, nullptr, nullptr);
            if (context)
                bit_cast<decltype(&eglDestroyContext)>(GetProcAddress(egl, "eglDestroyContext"))(display,
                                                                                                 context);
            if (surface)
                bit_cast<decltype(&eglDestroySurface)>(GetProcAddress(egl, "eglDestroySurface"))(display,
                                                                                                 surface);
            bit_cast<decltype(&eglTerminate)>(GetProcAddress(egl, "eglTerminate"))(display);
        }
        if (egl) FreeLibrary(egl);
        if (gles) FreeLibrary(gles);
        if (com) CoUninitialize();
    }

    // Read the default framebuffer after a real render, before presentation.
    void capture(const wchar_t* filename = L"frame.png") {
        using Microsoft::WRL::ComPtr;
        GLint fb = 0, align = 0;
        GLFN(glGetIntegerv)(GL_FRAMEBUFFER_BINDING, &fb);
        GLFN(glGetIntegerv)(GL_PACK_ALIGNMENT, &align);
        GLFN(glBindFramebuffer)(GL_FRAMEBUFFER, 0);
        GLFN(glPixelStorei)(GL_PACK_ALIGNMENT, 1);
        vector<u8> pixels(size_t(width) * height * 4);
        GLFN(glReadPixels)(0, 0, width, height, GL_RGBA, GL_UNSIGNED_BYTE, pixels.data());
        GLFN(glPixelStorei)(GL_PACK_ALIGNMENT, align);
        GLFN(glBindFramebuffer)(GL_FRAMEBUFFER, fb);
        auto error = GLFN(glGetError)();
        check(!error, "glReadPixels error " + hex32(error));
        for (u32 y = 0; y < height / 2; ++y)
            swap_ranges(pixels.begin() + 4 * width * y, pixels.begin() + 4 * width * (y + 1),
                        pixels.begin() + 4 * width * (height - 1 - y));
        u32 changed = 0;
        for (size_t i = 0; i < pixels.size(); i += 4) {
            swap(pixels[i], pixels[i + 2]);
            pixels[i + 3] = 255;
            if (memcmp(pixels.data(), pixels.data() + i, 3)) ++changed;
        }
        if (!com) {
            check(SUCCEEDED(CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED)), "COM");
            com = true;
        }
        ComPtr<IWICImagingFactory> factory;
        ComPtr<IWICStream> stream;
        ComPtr<IWICBitmapEncoder> encoder;
        ComPtr<IWICBitmapFrameEncode> output;
        check(SUCCEEDED(CoCreateInstance(CLSID_WICImagingFactory, nullptr, CLSCTX_INPROC_SERVER,
                                         IID_PPV_ARGS(&factory))),
              "WIC");
        check(SUCCEEDED(factory->CreateStream(&stream)) &&
                  SUCCEEDED(stream->InitializeFromFilename(filename, GENERIC_WRITE)),
              "WIC output");
        check(SUCCEEDED(factory->CreateEncoder(GUID_ContainerFormatPng, nullptr, &encoder)) &&
                  SUCCEEDED(encoder->Initialize(stream.Get(), WICBitmapEncoderNoCache)) &&
                  SUCCEEDED(encoder->CreateNewFrame(&output, nullptr)) &&
                  SUCCEEDED(output->Initialize(nullptr)) && SUCCEEDED(output->SetSize(width, height)),
              "WIC encoder");
        GUID fmt = GUID_WICPixelFormat32bppBGRA;
        check(SUCCEEDED(output->SetPixelFormat(&fmt)) && fmt == GUID_WICPixelFormat32bppBGRA &&
                  SUCCEEDED(output->WritePixels(height, width * 4, UINT(pixels.size()), pixels.data())) &&
                  SUCCEEDED(output->Commit()) && SUCCEEDED(encoder->Commit()),
              "WIC PNG");
        printf("frame %ux%u varied=%u draws=%llu uploads=%llu etc=%llu\n", width, height, changed, draws,
               uploads, etcUploads);
    }
};
