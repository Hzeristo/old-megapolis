// On the actual ANGLE adapter compare the framebuffer for the same
// filtered input with both allocation paths, including a subsequent edit.
static void testGraphics(Machine& m) {
    auto& gl = m.gl;
    constexpr int w = 128, h = 96;
    gl.open(w, h, nullptr);
    check(gl.storage2D, "no GLES 3 texture storage entry point");
    ImageStorage images;
    GLuint program = GLES(glCreateProgram)();
    auto compile = [&](GLenum type, const char* source) {
        auto shader = GLES(glCreateShader)(type);
        GLES(glShaderSource)(shader, 1, &source, nullptr);
        GLES(glCompileShader)(shader);
        GLint compiled = 0;
        GLES(glGetShaderiv)(shader, GL_COMPILE_STATUS, &compiled);
        check(compiled, "test shader");
        GLES(glAttachShader)(program, shader);
        GLES(glDeleteShader)(shader);
    };
    compile(GL_VERTEX_SHADER,
            "attribute vec2 p; varying vec2 uv; void main() { uv=(p+1.0)*0.5; gl_Position=vec4(p,0.0,1.0); }");
    compile(GL_FRAGMENT_SHADER, "precision mediump float; varying vec2 uv; uniform sampler2D image; void "
                                "main() { gl_FragColor=texture2D(image,uv); }");
    GLES(glBindAttribLocation)(program, 0, "p");
    GLES(glLinkProgram)(program);
    GLint linked = 0;
    GLES(glGetProgramiv)(program, GL_LINK_STATUS, &linked);
    check(linked, "test shader link");
    GLES(glUseProgram)(program);
    GLES(glUniform1i)(GLES(glGetUniformLocation)(program, "image"), 0);
    GLES(glViewport)(0, 0, w, h);
    GLES(glPixelStorei)(GL_UNPACK_ALIGNMENT, 1);
    GLES(glDisable)(GL_DITHER);
    GLfloat points[] = {-1, -1, 1, -1, -1, 1, 1, 1};
    GLES(glEnableVertexAttribArray)(0);
    GLES(glVertexAttribPointer)(0, 2, GL_FLOAT, GL_FALSE, 0, points);
    auto render = [&]() {
        GLES(glDrawArrays)(GL_TRIANGLE_STRIP, 0, 4);
        vector<u8> pixels(w * h * 4);
        GLES(glReadPixels)(0, 0, w, h, GL_RGBA, GL_UNSIGNED_BYTE, pixels.data());
        check(!GLES(glGetError)(), "ANGLE sampling failed");
        return pixels;
    };
    u32 seed = 1729;
    for (auto [fmt, type] : {pair{GL_RGB, GL_UNSIGNED_BYTE}, pair{GL_RGBA, GL_UNSIGNED_BYTE},
                             pair{GL_RGBA, GL_UNSIGNED_SHORT_4_4_4_4}, pair{GL_RGB, GL_UNSIGNED_SHORT_5_6_5}}) {
        for (auto [width, height] : {pair{64, 64}, pair{151, 127}}) {
            vector<u8> input(imageBytes(width, height, fmt, type, 1));
            for (auto& ch : input) {
                seed = 1664525u * seed + 1013904223u;
                ch = u8(seed >> 24);
            }
            array<vector<u8>, 2> reference;
            for (bool fixed : {false, true}) {
                GLuint id = 0;
                GLES(glGenTextures)(1, &id);
                GLES(glBindTexture)(GL_TEXTURE_2D, id);
                GLES(glTexParameteri)(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
                GLES(glTexParameteri)(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
                GLES(glTexParameteri)(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
                GLES(glTexParameteri)(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
                if (fixed) {
                    images.parameter(id, 0x1f242ae, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
                    check(images.define(gl, id, 0x1f96142, GL_TEXTURE_2D, 0, fmt, width, height, 0, fmt, type,
                                        input.data()),
                          "one level allocation");
                } else
                    GLES(glTexImage2D)(GL_TEXTURE_2D, 0, fmt, width, height, 0, fmt, type, input.data());
                for (int i = 0; i < 2; ++i) {
                    if (i) GLES(glTexSubImage2D)(GL_TEXTURE_2D, 0, 9, 13, 21, 17, fmt, type, input.data());
                    auto pixels = render();
                    if (!fixed)
                        reference[i] = move(pixels);
                    else
                        check(pixels == reference[i], "one-level sampling changed pixels");
                }
                check(reference[0] != reference[1], "test texture update was invisible");
                GLES(glDeleteTextures)(1, &id);
            }
        }
    }
    check(images.allocated == 8 && images.packed == 4, "texture allocation coverage");
    images.parameter(1, 0x1f242ae, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR);
    check(!images.candidate && !ImageStorage::format(GL_ALPHA, GL_UNSIGNED_BYTE),
          "unsupported texture misclassified");
    GLES(glUseProgram)(0);
    GLES(glDeleteProgram)(program);
    puts("PASS fixed texture and subimage RGBA8, RGB8, RGBA4444, RGB565 exact sampling");

    // Exercise the guest draw bridge with a separate reference shader.
    // The buffer is reused between calls and the sprites overlap, so
    // sorting by texture or borrowing the pointer would change the result.
    auto& batch = m.sprites;
    batch.open(gl, true, false);
    check(batch.program, "sprite setup");
    program = GLES(glCreateProgram)();
    compile(GL_VERTEX_SHADER, "attribute highp vec2 p; attribute mediump vec2 uv; attribute lowp vec4 col; "
                              "uniform highp mat4 mat; varying mediump vec2 t; varying lowp vec4 c; "
                              "void main(){gl_Position=mat*vec4(p,0.,1.);t=uv;c=col;}");
    compile(GL_FRAGMENT_SHADER, "precision mediump float; varying mediump vec2 t; varying lowp vec4 c; "
                                "uniform lowp sampler2D img; void main(){gl_FragColor=c*texture2D(img,t);}");
    GLES(glBindAttribLocation)(program, 0, "p");
    GLES(glBindAttribLocation)(program, 1, "uv");
    GLES(glBindAttribLocation)(program, 2, "col");
    GLES(glLinkProgram)(program);
    GLES(glGetProgramiv)(program, GL_LINK_STATUS, &linked);
    bool terrain = false;
    check(linked && !SpriteBatch::match(gl, program, terrain) && !terrain, "unknown shader falsely matched");
    GLES(glUseProgram)(program);
    batch.original = batch.current = program;
    batch.fromMatrix = GLES(glGetUniformLocation)(program, "mat");
    batch.fromTexture = GLES(glGetUniformLocation)(program, "img");
    const float matrix[] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1};
    GLES(glUniformMatrix4fv)(batch.fromMatrix, 1, GL_FALSE, matrix);
    GLES(glUniform1i)(batch.fromTexture, 0);
    array<GLuint, SpriteBatch::slots + 1> textures{};
    GLES(glGenTextures)(GLsizei(textures.size()), textures.data());
    for (GLuint name : textures) {
        u8 data[4 * 4 * 4];
        for (auto& value : data) {
            seed = seed * 1664525u + 1013904223u;
            value = u8(seed >> 24);
        }
        GLES(glBindTexture)(GL_TEXTURE_2D, name);
        GLES(glTexParameteri)(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
        GLES(glTexParameteri)(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
        GLES(glTexImage2D)(GL_TEXTURE_2D, 0, GL_RGBA, 4, 4, 0, GL_RGBA, GL_UNSIGNED_BYTE, data);
    }
    const u16 elements[] = {0, 2, 1, 1, 2, 3};
    GLES(glGenBuffers)(1, &gl.ibo);
    GLES(glBindBuffer)(GL_ELEMENT_ARRAY_BUFFER, gl.ibo);
    GLES(glBufferData)(GL_ELEMENT_ARRAY_BUFFER, sizeof elements, elements, GL_STATIC_DRAW);
    gl.indices[gl.ibo].replace(sizeof elements, elements);
    for (u32 i = 0; i < 3; i++) {
        gl.attribs[i] = {true,
                         i == 2 ? 4u : 2u,
                         u32(i == 2 ? GL_UNSIGNED_BYTE : GL_FLOAT),
                         i == 2 ? 1u : 0u,
                         20,
                         DATA + 8 * i,
                         0};
        GLES(glEnableVertexAttribArray)(i);
    }
    GLES(glEnable)(GL_BLEND);
    GLES(glBlendFunc)(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA);
    auto draw = [&](bool merge, bool partial = false) {
        m.opt.sprites = merge;
        GLES(glClearColor)(0.25f, 0.5f, 0.75f, 0.5f);
        GLES(glClear)(GL_COLOR_BUFFER_BIT);
        auto& r = m.cpu.Regs();
        r[14] = m.imageBase + 0x1f27727;
        for (u32 i = 0; i < 25; i++) {
            r[0] = GL_TEXTURE_2D;
            r[1] = textures[(i * 5) % textures.size()];
            m.glCall("glBindTexture");
            for (u32 j = 0; j < 4; j++) {
                const float u = float(j & 1), v = float(j >> 1);
                const float vertex[] = {-0.875f + u + float(i % 9) * 0.09375f,
                                        0.0625f - v + float(i % 5) * 0.15625f, u, v};
                auto p = m.bus.require(DATA + 20 * j, 20, 2);
                memcpy(p, vertex, 16);
                p[16] = u8(i * 7);
                p[17] = u8(245 - i * 5);
                p[18] = 240;
                p[19] = 190;
            }
            r[0] = GL_TRIANGLES;
            r[1] = partial && (i == 5 || i == 16) ? 3 : 6;
            r[2] = GL_UNSIGNED_SHORT;
            r[3] = 0;
            m.glCall("glDrawElements");
            if (i == 13) m.glCall("glFlush");
        }
        if (merge) batch.finishFrame(gl, m.textures, 1, 25);
        vector<u8> pixels(w * h * 4);
        GLES(glReadPixels)(0, 0, w, h, GL_RGBA, GL_UNSIGNED_BYTE, pixels.data());
        check(GLES(glGetError)() == GL_NO_ERROR, "sprite test GL error");
        return pixels;
    };
    auto unbatched = draw(false);
    auto combined = draw(true);
    check(unbatched == combined && batch.nonempty && batch.grouped == 25 && batch.submitted < 25 &&
              batch.submitted >= 3,
          "sprite order, reuse or flush boundary");
    // Seed the new path with one ordinary draw, then reuse the same guest
    // buffer for all subsequent quads. Compare the composited pixels with
    // the independent, unbatched draw above, including texture slot rollover.
    auto& b = m.bus;
    const auto batchPtr = b.allocate(QuadBridge::batchSize, true), vt = b.allocate(96, true);
    const auto image = b.allocate(44, true), handle = b.allocate(28, true), programInfo = b.allocate(384, true);
    const auto attrs = b.allocate(72, true), args = b.allocate(96, true);
    const auto field = [&](u32 offset, u32 value) { b.store(batchPtr + offset, value); };
    field(0, vt);
    field(4, bit_cast<u32>(1.f));
    field(16, bit_cast<u32>(1.f));
    field(108, 4096);
    field(144, DATA);
    field(148, 4);
    field(168, batchPtr + 176);
    field(172, 2);
    field(176, GL_TRIANGLES);
    field(180, 3);
    field(184, gl.ibo);
    field(372, gl.ibo);
    field(400, 1);
    field(656, programInfo);
    field(1024, batchPtr + 608);
    field(1036, 1);
    field(1044, attrs);
    field(1048, attrs + 72);
    b.store(vt + 36, m.imageBase + 0x1f27675);
    b.store(vt + 48, m.imageBase + 0x1f278e9);
    b.store(vt + 92, m.imageBase + 0x1f27d69);
    b.store(image + 8, handle);
    b.store(image + 16, batchPtr);
    b.store(handle + 4, 1u);
    b.store(handle + 12, 4u);
    b.store(handle + 16, 4u);
    for (u32 i = 0; i < 3; ++i) {
        b.store(attrs + i * 24 + 20, 14u);
        b.store<u8>(programInfo + 376 + i, 1);
    }
    auto issue = [&]() {
        auto& regs = m.cpu.Regs();
        regs[14] = m.imageBase + 0x1f27727;
        regs[0] = GL_TRIANGLES;
        regs[1] = 6;
        regs[2] = GL_UNSIGNED_SHORT;
        regs[3] = 0;
        regs[4] = batchPtr;
        m.glCall("glDrawElements");
    };
    GLES(glClear)(GL_COLOR_BUFFER_BIT);
    m.opt.upstream = true;
    for (u32 i = 0; i < 25; ++i) {
        auto currentTexture = textures[(i * 5) % textures.size()];
        b.store(handle + 24, currentTexture);
        auto& r = m.cpu.Regs();
        r[0] = image;
        r[1] = args + 28;
        r[2] = args + 60;
        r[3] = 0;
        r[13] = args;
        u32 tint = (190u << 24) | (240u << 16) | ((245 - i * 5) << 8) | (i * 7);
        field(248, tint);
        QuadBridge::Quad expected;
        for (u32 j = 0; j < 4; ++j) {
            const float u = float(j >> 1), v = float(j & 1);
            const float point[4] = {-0.875f + u + float(i % 9) * 0.09375f,
                                    0.0625f - v + float(i % 5) * 0.15625f, u, v};
            memcpy(b.require(r[1] + j * 8, 8, 2), point + 2, 8);
            memcpy(b.require(r[2] + j * 8, 8, 2), point, 8);
            memcpy(expected.data() + 20 * j, point, 16);
            memcpy(expected.data() + 20 * j + 16, &tint, 4);
        }
        if (i < 2) {
            r[0] = GL_TEXTURE_2D;
            r[1] = currentTexture;
            m.glCall("glBindTexture");
            field(224, currentTexture);
            memcpy(b.require(DATA, 80, 2), expected.data(), 80);
            if (!i) issue();
        } else {
            auto bridge = [&]() { return m.quads.draw(b, m.imageBase, r, gl, m.textures, batch); };
            if (i == 2) {
                field(408, 1);
                check(!bridge(), "changed matrix reused");
                field(408, 0);
                field(20, 1);
                check(!bridge(), "rotated image misclassified");
                field(20, 0);
            }
            check(bridge() && !memcmp(b.require(DATA, 80, 4), expected.data(), 80), "early quad mismatch");
        }
    }
    issue();
    batch.finishFrame(gl, m.textures, 2, 25, m.quads.dispatched);
    vector<u8> upstream(w * h * 4);
    GLES(glReadPixels)(0, 0, w, h, GL_RGBA, GL_UNSIGNED_BYTE, upstream.data());
    check(upstream == unbatched && m.quads.dispatched == 23 && GLES(glGetError)() == GL_NO_ERROR,
          "pre-GLES sprite pixels");
    for (auto ptr : {batchPtr, vt, image, handle, programInfo, attrs, args})
        b.release(ptr);
    puts("PASS pre-GLES quad generation, layout fallback and overlapping alpha pixels");
    GLint current{}, element{}, unit{};
    GLES(glGetIntegerv)(GL_CURRENT_PROGRAM, &current);
    GLES(glGetIntegerv)(GL_ELEMENT_ARRAY_BUFFER_BINDING, &element);
    GLES(glGetIntegerv)(GL_ACTIVE_TEXTURE, &unit);
    check(u32(current) == program && u32(element) == gl.ibo && unit == GL_TEXTURE0, "sprite state restore");
    auto mixed = draw(false, true);
    const auto prior = batch.stream.allocations;
    batch.stream.cursor = SpriteIndices::capacity - 4;
    check(draw(true, true) == mixed && batch.stream.regular && batch.stream.irregular &&
              batch.stream.allocations > prior && batch.stream.allocations < batch.stream.writes,
          "stream wrap, mixed indices or dynamic VBO reuse");
    batch.close(gl, m.textures);
    GLES(glUseProgram)(0);
    GLES(glDeleteProgram)(program);
    GLES(glDeleteTextures)(GLsizei(textures.size()), textures.data());
    GLES(glDeleteBuffers)(1, &gl.ibo);
    puts("PASS mixed textures, client vertex reuse, alpha order, slot overflow and original state");
}
