#include "decode.h"

#define PNG_STATIC
#include <png.h>
#include <string.h>
#include <zlib.h>

bool decodeDeflateBlock(const uint8_t* source, uint32_t size, uint8_t* scratch, uint32_t capacity) {
    if (!size || !capacity || !source || !scratch) return false;
    z_stream z = {0};
    z.next_in = (Bytef*)source;
    z.avail_in = size;
    z.next_out = scratch;
    z.avail_out = capacity;
    if (inflateInit2(&z, -15) != Z_OK) return false;
    const int result = inflate(&z, Z_FINISH);
    const bool exact = result == Z_STREAM_END && z.total_in == size && z.total_out == capacity;
    return inflateEnd(&z) == Z_OK && exact;
}

bool guestBytesMatch(const uint8_t* bytes, size_t size, uint32_t expected) {
    return size <= 4096 && crc32(0, bytes, (uInt)size) == expected;
}

typedef struct Reader {
    const uint8_t* data;
    size_t size, offset;
} Reader;

static void PNGAPI readData(png_structp png, png_bytep dest, png_size_t n) {
    Reader* in = (Reader*)png_get_io_ptr(png);
    if (n > in->size - in->offset) png_error(png, "incomplete PNG input");
    memcpy(dest, in->data + in->offset, n);
    in->offset += n;
}
static void PNGAPI fail(png_structp png, png_const_charp message) {
    (void)message;
    png_longjmp(png, 1);
}
static void PNGAPI warning(png_structp png, png_const_charp message) {
    (void)png;
    (void)message;
}

bool decodePng(const uint8_t* bytes, size_t length, uint32_t width, uint32_t height, uint32_t stride,
               uint8_t* output, size_t* consumed) {
    if (!consumed || !bytes || !output || length < 33 || length > 64 * 1024 * 1024 ||
        png_sig_cmp(bytes, 0, 8) || !width || !height || width > 4096 || height > 4096 ||
        (stride != width * 3 && stride != width * 4))
        return false;
    // The engine's own libpng handles interlacing and unusual pixel depths.
    if (bytes[28] || bytes[24] > 8 || (bytes[25] != 2 && bytes[25] != 6 && bytes[25] != 3)) return false;
    png_structp png = png_create_read_struct(PNG_LIBPNG_VER_STRING, NULL, fail, warning);
    if (!png) return false;
    png_infop info = png_create_info_struct(png);
    if (!info || setjmp(png_jmpbuf(png))) {
        png_destroy_read_struct(&png, info ? &info : NULL, NULL);
        return false;
    }
    Reader in = {bytes, length, 0};
    png_set_user_limits(png, 4096, 4096);
    png_set_read_fn(png, &in, readData);
    png_read_info(png, info);
    if (png_get_image_width(png, info) != width || png_get_image_height(png, info) != height)
        png_error(png, "unexpected image dimensions");
    if (png_get_color_type(png, info) == PNG_COLOR_TYPE_PALETTE) png_set_palette_to_rgb(png);
    if (png_get_valid(png, info, PNG_INFO_tRNS)) png_set_tRNS_to_alpha(png);
    png_read_update_info(png, info);
    if (png_get_rowbytes(png, info) != stride || png_get_bit_depth(png, info) != 8)
        png_error(png, "unexpected pixel format");
    for (uint32_t y = 0; y < height; y++)
        png_read_row(png, output + (size_t)y * stride, NULL);
    // 4.07's libpng leaves the final IDAT checksum unread until read_end.
    // Our libpng can consume the checksum eagerly. Restore the 4.07 cursor.
    size_t off = 8, end = 0;
    while (off + 12 <= length) {
        const size_t n = png_get_uint_32(bytes + off);
        if (n > length - off - 12) break;
        if (!memcmp(bytes + off + 4, "IDAT", 4))
            end = off + 8 + n;
        else if (end)
            break;
        off += 12 + n;
    }
    if (!end || (in.offset != end && in.offset != end + 4)) png_error(png, "different IDAT layout");
    *consumed = end;
    png_destroy_read_struct(&png, &info, NULL);
    return true;
}
