#pragma once
#include "bus.h"
#include <d2d1.h>
#include <dwrite.h>

// SmileService.makeBytes returns Android bitmap memory followed by four
// IntBuffer words: width, height, origin X and the baseline (both floats).
static vector<u32> smileBitmap(span<const u32> codes, double size) {
    using Microsoft::WRL::ComPtr;
    wstring text;
    if (codes.empty() || !(size > 0 && size <= 1024)) return vector<u32>(4);
    for (auto c : codes) {
        if (c <= 0xffff) {
            text.push_back(wchar_t(c));
        } else if (c <= 0x10ffff) {
            c -= 0x10000;
            text.push_back(wchar_t(0xd800 + (c >> 10)));
            text.push_back(wchar_t(0xdc00 + (c & 1023)));
        }
    }
    if (text.empty()) return vector<u32>(4);

    struct Apartment {
        HRESULT hr = CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
        ~Apartment() {
            if (SUCCEEDED(hr)) CoUninitialize();
        }
    } apartment;
    ComPtr<IDWriteFactory> fonts;
    ComPtr<IDWriteTextFormat> format;
    ComPtr<IDWriteTextLayout> layout;
    DWRITE_TEXT_METRICS metrics{};
    DWRITE_LINE_METRICS line{};
    UINT32 lines{};
    if (FAILED(DWriteCreateFactory(DWRITE_FACTORY_TYPE_SHARED, __uuidof(IDWriteFactory),
                                   reinterpret_cast<IUnknown**>(fonts.GetAddressOf()))) ||
        FAILED(fonts->CreateTextFormat(L"Segoe UI Emoji", nullptr, DWRITE_FONT_WEIGHT_NORMAL,
                                       DWRITE_FONT_STYLE_NORMAL, DWRITE_FONT_STRETCH_NORMAL, float(size), L"",
                                       &format)) ||
        FAILED(
            fonts->CreateTextLayout(text.data(), UINT32(text.size()), format.Get(), 4096, 4096, &layout)) ||
        FAILED(layout->GetMetrics(&metrics)) || FAILED(layout->GetLineMetrics(&line, 1, &lines)) || !lines ||
        metrics.width <= 0 || metrics.width > 4096 || metrics.height > 4096)
        return vector<u32>(4);
    const u32 w = u32(ceil(metrics.width)), h = u32(ceil(metrics.height));
    ComPtr<IWICImagingFactory> images;
    ComPtr<IWICBitmap> bitmap;
    ComPtr<ID2D1Factory> factory;
    ComPtr<ID2D1RenderTarget> target;
    ComPtr<ID2D1SolidColorBrush> brush;
    auto props = D2D1::RenderTargetProperties(
        D2D1_RENDER_TARGET_TYPE_SOFTWARE,
        D2D1::PixelFormat(DXGI_FORMAT_B8G8R8A8_UNORM, D2D1_ALPHA_MODE_PREMULTIPLIED), 96, 96);
    if (FAILED(CoCreateInstance(CLSID_WICImagingFactory, nullptr, CLSCTX_INPROC_SERVER,
                                IID_PPV_ARGS(&images))) ||
        FAILED(images->CreateBitmap(w, h, GUID_WICPixelFormat32bppPBGRA, WICBitmapCacheOnLoad, &bitmap)) ||
        FAILED(D2D1CreateFactory(D2D1_FACTORY_TYPE_SINGLE_THREADED, factory.GetAddressOf())) ||
        FAILED(factory->CreateWicBitmapRenderTarget(bitmap.Get(), props, &target)) ||
        FAILED(target->CreateSolidColorBrush(D2D1::ColorF(D2D1::ColorF::Black), &brush)))
        return vector<u32>(4);
    target->BeginDraw();
    target->Clear(D2D1::ColorF(0, 0.f));
    target->DrawTextLayout({}, layout.Get(), brush.Get(), D2D1_DRAW_TEXT_OPTIONS_ENABLE_COLOR_FONT);
    vector<u32> out(w * h);
    if (FAILED(target->EndDraw()) ||
        FAILED(bitmap->CopyPixels(nullptr, 4 * w, 4 * w * h, reinterpret_cast<BYTE*>(out.data()))))
        return vector<u32>(4);
    // WIC BGRA -> Android RGBA, both premultiplied.
    for (auto& pixel : out) pixel = (pixel & 0xff00ff00) | ((pixel & 255) << 16) | ((pixel >> 16) & 255);
    out.insert(out.end(), {w, h, 0, bit_cast<u32>(line.baseline)});
    return out;
}
