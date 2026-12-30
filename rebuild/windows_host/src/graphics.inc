static size_t imageBytes(u32 w, u32 h, u32 fmt, u32 type, u32 align) {
    check(w <= 16384 && h <= 16384, "texture extent");
    if (!w || !h) return 0;
    u32 channels = fmt == GL_RGBA || fmt == 0x80e1 ? 4 : fmt == GL_RGB ? 3 : fmt == GL_LUMINANCE_ALPHA ? 2 : 1;
    u32 bpp = 0;
    if (type == GL_UNSIGNED_BYTE) {
        check(channels > 1 || fmt == GL_ALPHA || fmt == GL_LUMINANCE, "texture format " + hex32(fmt));
        bpp = channels;
    } else if (type == GL_UNSIGNED_SHORT_5_5_5_1 || type == GL_UNSIGNED_SHORT_5_6_5 ||
               type == GL_UNSIGNED_SHORT_4_4_4_4)
        bpp = 2;
    else
        throw runtime_error("texture pixel type " + hex32(type));
    const u32 row = w * bpp;
    return size_t((row + align - 1) & ~(align - 1)) * (h - 1) + row;
}
static u32 scalarBytes(u32 t) {
    switch (t) {
    case GL_BYTE:
    case GL_UNSIGNED_BYTE:
        return 1;
    case GL_SHORT:
    case GL_UNSIGNED_SHORT:
        return 2;
    case GL_FIXED:
    case GL_FLOAT:
    case 0x1405:
        return 4;
    default:
        throw runtime_error("unknown vertex type " + hex32(t));
    }
}

static void validateVertices(Bus& bus, Angle& gl, u64 last) {
    check(last < (1u << 27), "vertex count");
    for (u32 i = 0; i < gl.attribs.size(); i++) {
        auto& v = gl.attribs[i];
        if (!v.enabled || v.vbo) continue;
        auto n = v.size * scalarBytes(v.type);
        auto* p = bus.require(v.pointer, (v.stride ? v.stride : n) * last + n, 4);
        if (gl.vbo) GLES(glBindBuffer)(GL_ARRAY_BUFFER, 0);
        GLES(glVertexAttribPointer)(i, v.size, v.type, GLboolean(v.norm), v.stride, p);
        if (gl.vbo) GLES(glBindBuffer)(GL_ARRAY_BUFFER, gl.vbo);
    }
}
void Machine::glCall(const string& name) {
    auto& r = cpu.Regs();
    const auto arg = [&](u32 n) { return n < 4 ? r[n] : bus.load<u32>(r[13] + 4 * (n - 4)); };
    auto f = [&](u32 n) { return bit_cast<float>(arg(n)); };
    const u32 a = r[0], b = r[1], c = r[2], d = r[3];
    if (opt.upstream && quads.test.owner) quads.observe(name, a, b, c, d, textures);
    if (opt.sprites && sprites.state(gl, textures, name, a, b, r[14] - imageBase, stage == "nativeGLRender"))
        return;
    if (name == "glGetString") {
        if (!gl.strings.contains(a)) {
            auto p = GLES(glGetString)(a);
            string s = p ? reinterpret_cast<const char*>(p) : "";
            if (a == GL_EXTENSIONS && gl.etc1ViaEtc2 &&
                s.find("GL_OES_compressed_ETC1_RGB8_texture") == string::npos)
                s += " GL_OES_compressed_ETC1_RGB8_texture";
            gl.strings[a] = p ? bus.text(s) : 0;
        }
        r[0] = gl.strings.at(a);
    } else if (name == "eglGetProcAddress") {
        string proc = bus.cstr(a);
        auto it = find(names.begin(), names.end(), proc);
        printf("egl.proc %s\n", proc.c_str());
        r[0] = it != names.end() && proc.starts_with("gl") ? 0x60000001 + 4 * u32(it - names.begin()) : 0;
    } else if (name == "glGetIntegerv") {
        if (a == GL_NUM_COMPRESSED_TEXTURE_FORMATS) {
            bus.store(b, u32(gl.compressed.size()));
            return;
        }
        if (a == GL_COMPRESSED_TEXTURE_FORMATS) {
            auto n = gl.compressed.size() * sizeof(GLint);
            if (n) memcpy(bus.require(b, n, 2), gl.compressed.data(), n);
            return;
        }
        array<GLint, 1024> vals{};
        GLES(glGetIntegerv)(a, vals.data());
        int n = (a == GL_VIEWPORT || a == GL_SCISSOR_BOX || a == GL_COLOR_WRITEMASK)
                    ? 4
                    : (a == GL_MAX_VIEWPORT_DIMS || a == GL_ALIASED_POINT_SIZE_RANGE ||
                       a == GL_ALIASED_LINE_WIDTH_RANGE)
                          ? 2
                          : 1;
        if (a == GL_SHADER_BINARY_FORMATS) GLES(glGetIntegerv)(GL_NUM_SHADER_BINARY_FORMATS, &n);
        check(n >= 0 && size_t(n) <= vals.size(), "GL integer count");
        if (n) memcpy(bus.require(b, 4 * n, 2), vals.data(), 4 * n);
    } else if (name == "glGetError") {
        r[0] = GLES(glGetError)();
        if (r[0]) printf("GL_ERROR %04x\n", r[0]);
    } else if (name == "glEnable")
        GLES(glEnable)(a);
    else if (name == "glDisable")
        GLES(glDisable)(a);
    else if (name == "glActiveTexture") {
        GLES(glActiveTexture)(a);
        if (opt.metrics || opt.singleLevel || opt.sprites) textures.unit = a - GL_TEXTURE0;
    } else if (name == "glClear")
        GLES(glClear)(a);
    else if (name == "glClearColor")
        GLES(glClearColor)(f(0), f(1), f(2), f(3));
    else if (name == "glClearDepthf")
        GLES(glClearDepthf)(f(0));
    else if (name == "glClearStencil")
        GLES(glClearStencil)(a);
    else if (name == "glColorMask")
        GLES(glColorMask)(a != 0, b != 0, c != 0, d != 0);
    else if (name == "glDepthMask")
        GLES(glDepthMask)(a != 0);
    else if (name == "glDepthFunc")
        GLES(glDepthFunc)(a);
    else if (name == "glBlendFunc")
        GLES(glBlendFunc)(a, b);
    else if (name == "glStencilFunc")
        GLES(glStencilFunc)(a, b, c);
    else if (name == "glStencilMask")
        GLES(glStencilMask)(a);
    else if (name == "glStencilOp")
        GLES(glStencilOp)(a, b, c);
    else if (name == "glFrontFace")
        GLES(glFrontFace)(a);
    else if (name == "glCullFace")
        GLES(glCullFace)(a);
    else if (name == "glLineWidth")
        GLES(glLineWidth)(f(0));
    else if (name == "glPolygonOffset")
        GLES(glPolygonOffset)(f(0), f(1));
    else if (name == "glViewport")
        GLES(glViewport)(a, b, c, d);
    else if (name == "glScissor")
        GLES(glScissor)(a, b, c, d);
    else if (name == "glFlush")
        GLES(glFlush)();
    else if (name == "glBindTexture") {
        GLES(glBindTexture)(a, b);
        if ((opt.metrics || opt.singleLevel || opt.sprites) && a == GL_TEXTURE_2D)
            textures.bindings.at(textures.unit) = b;
    } else if (name == "glGenTextures")
        GLES(glGenTextures)(a, static_cast<GLuint*>(static_cast<void*>(bus.require(b, 4ull * a, 2))));
    else if (name == "glDeleteTextures") {
        auto ids = reinterpret_cast<GLuint*>(bus.require(b, 4ull * a, 4));
        GLES(glDeleteTextures)(a, ids);
        if (opt.singleLevel) textures.images.candidate = 0;
        if (opt.metrics || opt.singleLevel || opt.sprites)
            for (u32 j = 0; j < a; ++j)
                textures.remove(ids[j]);
    } else if (name == "glGenerateMipmap")
        GLES(glGenerateMipmap)(a);
    else if (name == "glTexParameteri") {
        GLES(glTexParameteri)(a, b, c);
        if (opt.singleLevel && a == GL_TEXTURE_2D)
            textures.images.parameter(textures.bindings.at(textures.unit), (r[14] - imageBase) & ~1u, b, c);
    } else if (name == "glPixelStorei") {
        check(b == 1 || b == 2 || b == 4 || b == 8, "GL alignment");
        if (a == GL_UNPACK_ALIGNMENT) gl.unpack = b;
        if (a == GL_PACK_ALIGNMENT) gl.pack = b;
        GLES(glPixelStorei)(a, b);
    } else if (name == "glTexImage2D" || name == "glTexSubImage2D") {
        const bool sub = name == "glTexSubImage2D";
        const u32 w = sub ? arg(4) : d, h = sub ? arg(5) : arg(4), fmt = arg(6), type = arg(7), ptr = arg(8);
        check(!sub || ptr, "missing texture region");
        auto pixels = ptr ? bus.require(ptr, imageBytes(w, h, fmt, type, gl.unpack), 4) : nullptr;
        const auto before = opt.metrics ? TextureStats::Clock::now() : TextureStats::Clock::time_point{};
        if (sub)
            GLES(glTexSubImage2D)(a, b, c, d, w, h, fmt, type, pixels);
        else if (!opt.singleLevel ||
                 !textures.images.define(gl, textures.bindings.at(textures.unit), (r[14] - imageBase) & ~1u, a,
                                         b, c, w, h, arg(5), fmt, type, pixels))
            GLES(glTexImage2D)(a, b, c, w, h, arg(5), fmt, type, pixels);
        if (opt.metrics) textures.upload(before, imageBytes(w, h, fmt, type, gl.unpack), !sub, b);
        ++gl.uploads;
    } else if (name == "glCompressedTexImage2D") {
        textures.images.candidate = 0;
        const auto n = arg(6), ptr = arg(7);
        u32 format = c;
        if (c == Angle::ETC1) {
            const u32 h = arg(4);
            check(d <= 16384 && h <= 16384 && n == ((d + 3) / 4) * ((h + 3) / 4) * 8, "ETC1 block count");
            if (gl.etc1ViaEtc2) format = Angle::ETC2_RGB8;
            ++gl.etcUploads;
        }
        const auto before = opt.metrics ? TextureStats::Clock::now() : TextureStats::Clock::time_point{};
        GLES(glCompressedTexImage2D)
        (a, b, format, d, arg(4), arg(5), n, ptr ? bus.require(ptr, n, 4) : nullptr);
        if (opt.metrics) textures.upload(before, n, true, b);
        ++gl.uploads;
    } else if (name == "glCopyTexSubImage2D")
        GLES(glCopyTexSubImage2D)(a, b, c, d, arg(4), arg(5), arg(6), arg(7));
    else if (name == "glReadPixels") {
        const auto fmt = arg(4), typ = arg(5);
        GLES(glReadPixels)(a, b, c, d, fmt, typ, bus.require(arg(6), imageBytes(c, d, fmt, typ, gl.pack), 2));
    } else if (name == "glGenFramebuffers")
        GLES(glGenFramebuffers)(a, reinterpret_cast<GLuint*>(bus.require(b, 4ull * a, 2)));
    else if (name == "glGenRenderbuffers")
        GLES(glGenRenderbuffers)(a, reinterpret_cast<GLuint*>(bus.require(b, 4ull * a, 2)));
    else if (name == "glDeleteFramebuffers")
        GLES(glDeleteFramebuffers)(a, reinterpret_cast<GLuint*>(bus.require(b, 4ull * a, 4)));
    else if (name == "glDeleteRenderbuffers")
        GLES(glDeleteRenderbuffers)(a, reinterpret_cast<GLuint*>(bus.require(b, 4ull * a, 4)));
    else if (name == "glBindFramebuffer")
        GLES(glBindFramebuffer)(a, b);
    else if (name == "glBindRenderbuffer")
        GLES(glBindRenderbuffer)(a, b);
    else if (name == "glCheckFramebufferStatus")
        r[0] = GLES(glCheckFramebufferStatus)(a);
    else if (name == "glFramebufferRenderbuffer")
        GLES(glFramebufferRenderbuffer)(a, b, c, d);
    else if (name == "glRenderbufferStorage")
        GLES(glRenderbufferStorage)(a, b, c, d);
    else if (name == "glFramebufferTexture2D")
        GLES(glFramebufferTexture2D)(a, b, c, d, arg(4));
    else if (name == "glGenBuffers")
        GLES(glGenBuffers)(a, reinterpret_cast<GLuint*>(bus.require(b, 4ull * a, 2)));
    else if (name == "glDeleteBuffers") {
        auto p = reinterpret_cast<GLuint*>(bus.require(b, 4ull * a, 4));
        GLES(glDeleteBuffers)(a, p);
        for (u32 i = 0; i < a; i++) {
            gl.indices.erase(p[i]);
            if (gl.vbo == p[i]) gl.vbo = 0;
            if (gl.ibo == p[i]) gl.ibo = 0;
        }
    } else if (name == "glBindBuffer") {
        check(a == GL_ARRAY_BUFFER || a == GL_ELEMENT_ARRAY_BUFFER, "buffer type");
        GLES(glBindBuffer)(a, b);
        if (a == GL_ARRAY_BUFFER)
            gl.vbo = b;
        else
            gl.ibo = b;
    } else if (name == "glBufferData") {
        check(b <= 0x10000000, "buffer capacity");
        auto p = (c && b) ? bus.require(c, b, 4) : nullptr;
        GLES(glBufferData)(a, b, p, d);
        const auto id = a == GL_ELEMENT_ARRAY_BUFFER ? gl.ibo : gl.vbo;
        if (id && (a == GL_ELEMENT_ARRAY_BUFFER || gl.indices.contains(id))) gl.indices[id].replace(b, p);
    } else if (name == "glBufferSubData") {
        if (!c) return;
        check(a == GL_ARRAY_BUFFER || a == GL_ELEMENT_ARRAY_BUFFER, "buffer update target");
        auto p = bus.require(d, c, 4);
        auto it = gl.indices.find(a == GL_ELEMENT_ARRAY_BUFFER ? gl.ibo : gl.vbo);
        if (it != gl.indices.end()) it->second.update(b, c, p);
        GLES(glBufferSubData)(a, b, c, p);
    } else if (name == "glVertexAttribPointer") {
        auto& v = gl.attribs.at(a);
        v.size = b;
        v.type = c;
        v.norm = d;
        v.stride = arg(4);
        v.pointer = arg(5);
        v.vbo = gl.vbo;
        check(b > 0 && b <= 4 && v.stride < 65536, "attribute format");
        if (v.vbo) GLES(glVertexAttribPointer)
        (a, b, c, GLboolean(d), v.stride, reinterpret_cast<void*>(uintptr_t(v.pointer)));
    } else if (name == "glEnableVertexAttribArray") {
        gl.attribs.at(a).enabled = true;
        GLES(glEnableVertexAttribArray)(a);
    } else if (name == "glDisableVertexAttribArray") {
        gl.attribs.at(a).enabled = false;
        GLES(glDisableVertexAttribArray)(a);
    } else if (name == "glGetVertexAttribPointerv") {
        check(b == GL_VERTEX_ATTRIB_ARRAY_POINTER, "attribute pointer");
        bus.store(c, gl.attribs.at(a).pointer);
    } else if (name == "glGetVertexAttribiv") {
        GLint result[4]{};
        GLES(glGetVertexAttribiv)(a, b, result);
        size_t n = b == GL_CURRENT_VERTEX_ATTRIB ? 16 : 4;
        memcpy(bus.require(c, n, 2), result, n);
    } else if (name == "glDrawArrays") {
        if (!c) return;
        validateVertices(bus, gl, u64(b) + c - 1);
        GLES(glDrawArrays)(a, b, c);
        ++gl.draws;
    } else if (name == "glDrawElements") {
        if (!b) return;
        const u32 n = scalarBytes(c);
        check(b <= 1u << 24, "element count");
        const size_t len = b * n;
        const u8* indices = gl.ibo ? nullptr : bus.require(d, len, 4);
        if (gl.ibo) check(gl.indices.at(gl.ibo).contains(d, len), "index buffer bounds");
        bool combined = false;
        if (any_of(gl.attribs.begin(), gl.attribs.end(), [](const auto& v) { return v.enabled && !v.vbo; })) {
            auto range = gl.ibo ? gl.indexRange(d, b, n)
                                : IndexRange{indices, IndexRange::maximum(indices, b, n), false};
            check(range.bytes != nullptr, "uninitialized index buffer");
            if (opt.sprites && (r[14] - imageBase) == 0x1f27727)
                combined = sprites.append(bus, gl, textures, a, b, c, d, range);
            if (!combined) {
                if (opt.sprites) sprites.flush(gl, textures);
                validateVertices(bus, gl, range.largest);
            }
        } else if (opt.sprites) {
            sprites.flush(gl, textures);
        }
        if (opt.upstream && !quads.test.owner && r[14] - imageBase == 0x1f27727) {
            if (combined)
                quads.prime(bus, r[4]);
            else if (spriteRuns.enabled && sprites.ground && sprites.current == sprites.ground &&
                     !textures.unit && SpriteBatch::layout(gl))
                quads.prime(bus, r[4], true);
        }
        if (!combined) {
            GLES(glDrawElements)(a, b, c, gl.ibo ? reinterpret_cast<const void*>(uintptr_t(d)) : indices);
        }
        ++gl.draws;
    } else if (name == "glCreateShader")
        r[0] = GLES(glCreateShader)(a);
    else if (name == "glCreateProgram")
        r[0] = GLES(glCreateProgram)();
    else if (name == "glDeleteShader")
        GLES(glDeleteShader)(a);
    else if (name == "glDeleteProgram")
        GLES(glDeleteProgram)(a);
    else if (name == "glAttachShader")
        GLES(glAttachShader)(a, b);
    else if (name == "glShaderSource") {
        check(b > 0 && b <= 4096, "shader string count");
        vector<string> parts;
        vector<const char*> ptrs;
        vector<GLint> lengths;
        for (u32 i = 0; i < b; i++) {
            const u32 ptr = bus.load<u32>(c + i * 4);
            const int32_t length = d ? int32_t(bus.load<u32>(d + i * 4)) : -1;
            if (length < 0)
                parts.push_back(bus.cstr(ptr));
            else
                parts.emplace_back(reinterpret_cast<const char*>(bus.require(ptr, size_t(length), 4)),
                                   size_t(length));
            lengths.push_back(GLint(parts.back().size()));
        }
        for (auto& part : parts)
            ptrs.push_back(part.data());
        GLES(glShaderSource)(a, b, ptrs.data(), lengths.data());
    } else if (name == "glCompileShader")
        GLES(glCompileShader)(a);
    else if (name == "glLinkProgram") {
        GLES(glLinkProgram)(a);
        if (opt.sprites) sprites.linked(gl, a);
    } else if (name == "glUseProgram")
        GLES(glUseProgram)(a);
    else if (name == "glGetShaderiv" || name == "glGetProgramiv") {
        GLint tmp{};
        if (name == "glGetShaderiv")
            GLES(glGetShaderiv)(a, b, &tmp);
        else
            GLES(glGetProgramiv)(a, b, &tmp);
        bus.store(c, tmp);
    } else if (name == "glGetProgramInfoLog" || name == "glGetShaderInfoLog") {
        auto dest = b ? reinterpret_cast<char*>(bus.require(d, b, 2)) : nullptr;
        GLsizei written{};
        if (name == "glGetShaderInfoLog")
            GLES(glGetShaderInfoLog)(a, b, &written, dest);
        else
            GLES(glGetProgramInfoLog)(a, b, &written, dest);
        if (c) bus.store(c, written);
        if (written) printf("shader %.*s\n", min(written, 500), dest);
    } else if (name == "glBindAttribLocation")
        GLES(glBindAttribLocation)(a, b, bus.cstr(c).c_str());
    else if (name == "glGetAttribLocation")
        r[0] = u32(GLES(glGetAttribLocation)(a, bus.cstr(b).c_str()));
    else if (name == "glGetUniformLocation")
        r[0] = u32(GLES(glGetUniformLocation)(a, bus.cstr(b).c_str()));
    else if (name == "glUniform1i")
        GLES(glUniform1i)(a, b);
    else if (name == "glUniform1f")
        GLES(glUniform1f)(a, f(1));
    else if (name == "glUniform2f")
        GLES(glUniform2f)(a, f(1), f(2));
    else if (name == "glUniform4f")
        GLES(glUniform4f)(a, f(1), f(2), f(3), f(4));
    else if (name == "glUniform3fv")
        GLES(glUniform3fv)(a, b, reinterpret_cast<float*>(bus.require(c, 12ull * b, 4)));
    else if (name == "glUniform4fv")
        GLES(glUniform4fv)(a, b, reinterpret_cast<float*>(bus.require(c, 16ull * b, 4)));
    else if (name == "glUniformMatrix3fv")
        GLES(glUniformMatrix3fv)(a, b, GLboolean(c), reinterpret_cast<float*>(bus.require(d, 36ull * b, 4)));
    else if (name == "glUniformMatrix4fv")
        GLES(glUniformMatrix4fv)(a, b, GLboolean(c), reinterpret_cast<float*>(bus.require(d, 64ull * b, 4)));
    else
        throw runtime_error("GL not ready " + name);
}
