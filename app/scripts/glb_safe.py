#!/usr/bin/env python3
"""
Memory-saving replacement for glbopti.js, same command line.

Downscales the textures of a GLB for the 3D viewer. glbopti.js decodes all textures
at once (measured: 288 MB GLB, 3.7 GB peak); this script processes them one by one in a
small thread pool, so memory use does not depend on the size of the GLB. Geometry is
copied unchanged (ODM already writes it Draco compressed).

  glb_safe.py --input in.glb --output out.glb --texture-rescale 2 [--threads 4] [--quality 85]

Exit code != 0 on failure (the caller then falls back to the original GLB).
"""
import argparse, io, json, mmap, os, struct, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

from PIL import Image

Image.MAX_IMAGE_PIXELS = None

GLB_MAGIC = 0x46546C67
CHUNK_JSON = 0x4E4F534A
CHUNK_BIN = 0x004E4942


def pad4(n):
    return (4 - n % 4) % 4


def read_glb(mm):
    magic, version, length = struct.unpack_from("<III", mm, 0)
    if magic != GLB_MAGIC or version != 2:
        raise ValueError("not a GLB v2 file")
    off = 12
    js = None
    bin_off = bin_len = None
    while off < length:
        clen, ctype = struct.unpack_from("<II", mm, off)
        off += 8
        if ctype == CHUNK_JSON:
            js = json.loads(bytes(mm[off:off + clen]).decode("utf-8"))
        elif ctype == CHUNK_BIN and bin_off is None:
            bin_off, bin_len = off, clen
        off += clen
    if js is None or bin_off is None:
        raise ValueError("missing JSON or BIN chunk")
    return js, bin_off, bin_len


def image_size(data):
    with Image.open(io.BytesIO(data)) as im:
        return im.size


def resize_image(data, mime, target, quality):
    with Image.open(io.BytesIO(data)) as im:
        w, h = im.size
        if max(w, h) <= target:
            return None  # keep as is
        s = target / float(max(w, h))
        nw, nh = max(1, int(round(w * s))), max(1, int(round(h * s)))
        if im.format == "JPEG":
            # Decode JPEG at reduced size (DCT scaling 1/2..1/8), then finish
            # with Lanczos: saves memory and time.
            im.draft("RGB", (nw, nh))
        if mime == "image/jpeg":
            im = im.convert("RGB") if im.mode not in ("RGB", "L") else im
        small = im.resize((nw, nh), Image.LANCZOS)
    out = io.BytesIO()
    if mime == "image/jpeg":
        small.save(out, "JPEG", quality=quality, optimize=True)
    elif mime == "image/png":
        small.save(out, "PNG", optimize=False, compress_level=6)
    elif mime == "image/webp":
        small.save(out, "WEBP", quality=quality)
    else:
        return None
    return out.getvalue()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--texture-rescale", type=int, default=None)
    ap.add_argument("--texture-size", type=int, default=None)
    ap.add_argument("--threads", type=int, default=int(os.environ.get("GLB_SAFE_THREADS", "4")))
    ap.add_argument("--quality", type=int, default=85)
    ap.add_argument("--test", action="store_true")
    a = ap.parse_args()

    if a.test:
        open(a.output, "w").write("test")
        return 0

    with open(a.input, "rb") as f:
        mm = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        js, bin_off, bin_len = read_glb(mm)
        views = js.get("bufferViews", [])
        images = js.get("images", [])

        def view_bytes(i):
            v = views[i]
            o = bin_off + v.get("byteOffset", 0)
            return mm[o:o + v["byteLength"]]

        img_views = {}
        for img in images:
            if "bufferView" in img:
                img_views[img["bufferView"]] = img.get("mimeType", "image/jpeg")

        # Same target as glbopti.js: longest side of all textures / rescale
        if a.texture_rescale:
            dim = 0
            for vi in img_views:
                dim = max(dim, max(image_size(view_bytes(vi))))
            target = max(1, dim // a.texture_rescale) if dim else 512
        else:
            target = a.texture_size or 512

        # Downscale textures into a temp file (memory stays flat)
        tmpdir = os.path.dirname(os.path.abspath(a.output))
        tmp = tempfile.TemporaryFile(dir=tmpdir)
        new_img = {}  # view index -> (offset in tmp, length)

        def work(vi):
            return vi, resize_image(view_bytes(vi), img_views[vi], target, a.quality)

        order = sorted(img_views)
        with ThreadPoolExecutor(max_workers=max(1, a.threads)) as ex:
            # map() yields in order
            for vi, data in ex.map(work, order):
                if data is not None:
                    pos = tmp.tell()
                    tmp.write(data)
                    new_img[vi] = (pos, len(data))

        # Recompute the layout
        new_views = []
        cur = 0
        for i, v in enumerate(views):
            nv = dict(v)
            ln = new_img[i][1] if i in new_img else v["byteLength"]
            cur += pad4(cur)
            nv["byteOffset"] = cur
            nv["byteLength"] = ln
            nv["buffer"] = 0
            new_views.append(nv)
            cur += ln
        bin_total = cur + pad4(cur)
        js["bufferViews"] = new_views
        js["buffers"] = [{"byteLength": bin_total}]
        jtxt = json.dumps(js, separators=(",", ":")).encode("utf-8")
        jtxt += b" " * pad4(len(jtxt))
        total = 12 + 8 + len(jtxt) + 8 + bin_total

        with open(a.output, "wb") as out:
            out.write(struct.pack("<III", GLB_MAGIC, 2, total))
            out.write(struct.pack("<II", len(jtxt), CHUNK_JSON))
            out.write(jtxt)
            out.write(struct.pack("<II", bin_total, CHUNK_BIN))
            cur = 0
            for i, v in enumerate(new_views):
                p = v["byteOffset"] - cur
                if p:
                    out.write(b"\x00" * p)
                    cur += p
                if i in new_img:
                    pos, ln = new_img[i]
                    tmp.seek(pos)
                    left = ln
                    while left:
                        chunk = tmp.read(min(left, 16 << 20))
                        out.write(chunk)
                        left -= len(chunk)
                else:
                    o = bin_off + views[i].get("byteOffset", 0)
                    ln = views[i]["byteLength"]
                    s = 0
                    while s < ln:
                        e = min(ln, s + (64 << 20))
                        out.write(mm[o + s:o + e])
                        s = e
                cur += v["byteLength"]
            if bin_total - cur:
                out.write(b"\x00" * (bin_total - cur))
        tmp.close()
        mm.close()
    if os.environ.get("GLB_SAFE_STATS"):
        import resource
        print("[glb_safe] textures %d (downscaled %d, target %d px), maxRSS %d MB" % (
            len(img_views), len(new_img), target,
            resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print("[glb_safe] ERROR: %s" % e, file=sys.stderr)
        sys.exit(1)
