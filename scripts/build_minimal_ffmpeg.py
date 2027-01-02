"""编译仅用于内置录屏的精简静态 ffmpeg（Windows x64）。

只保留 rawvideo 管道输入、缩放、MP4 封装与少量编码器：
  - libx264（CPU H.264，兼容性最好）
  - h264_mf（Windows Media Foundation H.264，系统自带硬编/软编接口）
  - h264_nvenc（NVIDIA 硬编，运行时显卡不支持会由应用回退）
  - mpeg4（极速软编兜底）

相比官方发行版 ~100MB 的 ffmpeg.exe，这个精简版实测约 5.5MB，且完全静态链接、无外部 DLL 依赖。
脚本会自动在 build/_mingw_root 下准备最小 MinGW 工具链（MSYS2 包），无需全局安装 MSYS2。
用法：python scripts/build_minimal_ffmpeg.py [--output vendor/ffmpeg/ffmpeg.exe] [--jobs 8]
"""
import argparse
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MSYS2_UCRT = "https://repo.msys2.org/mingw/ucrt64/"
FFMPEG_URL = "https://ffmpeg.org/releases/ffmpeg-7.1.1.tar.xz"
X264_URL = "https://code.videolan.org/videolan/x264/-/archive/stable/x264-stable.tar.bz2"
NV_HDR_URL = "https://github.com/FFmpeg/nv-codec-headers/archive/refs/tags/n12.1.14.1.tar.gz"

MINGW_PKGS = [
    "mingw-w64-ucrt-x86_64-gcc-",
    "mingw-w64-ucrt-x86_64-binutils-",
    "mingw-w64-ucrt-x86_64-crt-git-",
    "mingw-w64-ucrt-x86_64-headers-git-",
    "mingw-w64-ucrt-x86_64-libwinpthread-git-",
    "mingw-w64-ucrt-x86_64-winpthreads-git-",
    "mingw-w64-ucrt-x86_64-make-",
    "mingw-w64-ucrt-x86_64-gcc-libs-",
    "mingw-w64-ucrt-x86_64-gmp-",
    "mingw-w64-ucrt-x86_64-mpfr-",
    "mingw-w64-ucrt-x86_64-mpc-",
    "mingw-w64-ucrt-x86_64-isl-",
    "mingw-w64-ucrt-x86_64-zstd-",
    "mingw-w64-ucrt-x86_64-zlib-",
    "mingw-w64-ucrt-x86_64-libiconv-",
]
NASM_PKG_PREFIX = "nasm-"
NASM_URL = "https://repo.msys2.org/msys/x86_64/"


def download(url, dest):
    if os.path.isfile(dest) and os.path.getsize(dest) > 10000:
        return dest
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    print(f"[download] {url}", flush=True)
    req = urllib.request.Request(url, headers={"User-Agent": "daigan-toolbox-build"})
    data = urllib.request.urlopen(req, timeout=300).read()
    tmp = dest + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, dest)
    return dest


def _zstd_decompress(data):
    try:
        from compression import zstd
        return zstd.decompress(data)
    except ImportError:
        pass
    import zstandard
    return zstandard.ZstdDecompressor().decompress(data)


def _extract_pkg(data, root, prefix):
    raw = _zstd_decompress(data)
    members = {}
    links = []
    with tarfile.open(fileobj=io.BytesIO(raw)) as tf:
        for m in tf.getmembers():
            if not m.name.startswith(prefix):
                continue
            dest = os.path.join(root, m.name.replace("/", os.sep))
            if m.isdir():
                os.makedirs(dest, exist_ok=True)
            elif m.isfile():
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with tf.extractfile(m) as src, open(dest, "wb") as out:
                    shutil.copyfileobj(src, out)
                os.chmod(dest, m.mode | 0o600)
                members[m.name] = dest
            elif m.islnk() or m.issym():
                target = m.linkname if m.islnk() else os.path.normpath(
                    os.path.join(os.path.dirname(m.name), m.linkname))
                links.append((dest, target))
        for dest, target in links:
            src = members.get(target)
            if src and os.path.isfile(src):
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                if os.path.exists(dest):
                    os.remove(dest)
                shutil.copyfile(src, dest)


def ensure_mingw(root):
    ucrt_bin = os.path.join(root, "ucrt64", "bin")
    gcc = os.path.join(ucrt_bin, "gcc.exe")
    make = os.path.join(ucrt_bin, "mingw32-make.exe")
    nasm = os.path.join(root, "usr", "bin", "nasm.exe")
    if not (os.path.isfile(gcc) and os.path.isfile(make)):
        dl_dir = os.path.join(root, "_pkgs")
        html = urllib.request.urlopen(MSYS2_UCRT, timeout=60).read().decode("utf-8", "ignore")
        all_files = set(re.findall(r'href="([^"]+\.pkg\.tar\.zst)"', html))
        for prefix in MINGW_PKGS:
            matches = sorted(f for f in all_files if re.match(re.escape(prefix) + r"\d", f))
            if not matches:
                raise RuntimeError(f"MSYS2 找不到包 {prefix}")
            fn = matches[-1]
            path = download(MSYS2_UCRT + fn, os.path.join(dl_dir, fn))
            _extract_pkg(open(path, "rb").read(), root, "ucrt64/")
    if not os.path.isfile(nasm):
        dl_dir = os.path.join(root, "_pkgs")
        html = urllib.request.urlopen(NASM_URL, timeout=60).read().decode("utf-8", "ignore")
        all_files = set(re.findall(r'href="([^"]+\.pkg\.tar\.zst)"', html))
        matches = sorted(f for f in all_files if re.match(re.escape(NASM_PKG_PREFIX) + r"\d", f))
        fn = matches[-1]
        path = download(NASM_URL + fn, os.path.join(dl_dir, fn))
        _extract_pkg(open(path, "rb").read(), root, "usr/")

    cross_bin = os.path.join(root, "ucrt64", "x86_64-w64-mingw32", "bin")
    os.makedirs(cross_bin, exist_ok=True)
    for tool in ("ar.exe", "nm.exe", "ranlib.exe", "strip.exe"):
        src = os.path.join(ucrt_bin, tool)
        dst = os.path.join(cross_bin, tool)
        if os.path.isfile(src) and not os.path.exists(dst):
            shutil.copyfile(src, dst)
    for tool in ("gcc.exe", "ar.exe", "ld.bfd.exe", "nm.exe", "ranlib.exe", "strip.exe", "strings.exe"):
        short = "ld" if tool == "ld.bfd.exe" else tool
        src = os.path.join(ucrt_bin, tool)
        dst = os.path.join(ucrt_bin, "x86_64-w64-mingw32-" + short)
        if os.path.isfile(src) and not os.path.exists(dst):
            shutil.copyfile(src, dst)

    manifest_o = os.path.join(root, "ucrt64", "lib", "default-manifest.o")
    if not os.path.isfile(manifest_o):
        tmpdir = os.path.join(root, "manifest_gen")
        os.makedirs(tmpdir, exist_ok=True)
        xml = os.path.join(tmpdir, "manifest.xml")
        with open(xml, "w", encoding="utf-8") as f:
            f.write('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                    '<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">'
                    '<trustInfo xmlns="urn:schemas-microsoft-com:asm.v3"><security><requestedPrivileges>'
                    '<requestedExecutionLevel level="asInvoker" uiAccess="false"/>'
                    '</requestedPrivileges></security></trustInfo></assembly>')
        rc = os.path.join(tmpdir, "manifest.rc")
        with open(rc, "w", encoding="ascii") as f:
            f.write('1 24 "manifest.xml"\n')
        subprocess.check_call([os.path.join(ucrt_bin, "windres.exe"), "manifest.rc", "-O", "coff", manifest_o],
                              cwd=tmpdir)
    return ucrt_bin, make, os.path.dirname(nasm)


def find_bash():
    for cand in (r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files\Git\usr\bin\bash.exe",
                 shutil.which("bash") or ""):
        if cand and os.path.isfile(cand):
            return os.path.abspath(cand)
    raise RuntimeError("找不到 Git Bash（bash.exe），无法运行 configure")


def find_sh():
    for cand in (r"C:\Program Files\Git\usr\bin\sh.exe", r"C:\Program Files\Git\bin\sh.exe"):
        if os.path.isfile(cand):
            return cand.replace(os.sep, "/")
    raise RuntimeError("找不到 sh.exe")


def extract_archive(archive, workdir):
    with tarfile.open(archive, "r:*") as tf:
        tf.extractall(workdir, filter="data")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", default=os.path.join(ROOT, "vendor", "ffmpeg", "ffmpeg.exe"))
    ap.add_argument("--jobs", type=int, default=max(2, (os.cpu_count() or 4) // 2))
    args = ap.parse_args()
    output = os.path.abspath(args.output)

    work = os.path.join(ROOT, "build", "_ffsrc")
    mingw_root = os.path.join(ROOT, "build", "_mingw_root")
    os.makedirs(work, exist_ok=True)
    ucrt_bin, make_exe, nasm_dir = ensure_mingw(mingw_root)
    bash = find_bash()
    sh_win = find_sh()

    def msys_path_of(p):
        drive, rest = os.path.splitdrive(os.path.abspath(p))
        return "/" + drive[0].lower() + rest.replace(os.sep, "/")

    git_root = os.path.dirname(os.path.dirname(bash))
    git_usr_bin = os.path.join(git_root, "usr", "bin")
    git_bin = os.path.join(git_root, "bin")
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join([ucrt_bin, nasm_dir, git_usr_bin, git_bin, os.environ.get("PATH", "")])
    env.pop("SHELL", None)

    x264_src = os.path.join(work, "x264-stable")
    if not os.path.isdir(x264_src):
        extract_archive(download(X264_URL, os.path.join(work, "x264-stable.tar.bz2")), work)
    x264_prefix = os.path.join(work, "x264-install")
    libx264 = os.path.join(x264_prefix, "lib", "libx264.a")
    if not os.path.isfile(libx264):
        print("[build] libx264 ...", flush=True)
        cmd = [bash, "./configure", f"--prefix={x264_prefix.replace(os.sep, '/')}",
               "--enable-static", "--disable-cli", "--enable-pic"]
        subprocess.check_call(cmd, cwd=x264_src, env=env)
        subprocess.check_call([make_exe, f"-j{args.jobs}", f"SHELL={sh_win}"], cwd=x264_src, env=env)
        subprocess.check_call([make_exe, f"SHELL={sh_win}", "install"], cwd=x264_src, env=env)

    nv_dir = os.path.join(work, "nv-codec-headers-n12.1.14.1")
    if not os.path.isdir(nv_dir):
        extract_archive(download(NV_HDR_URL, os.path.join(work, "nv-codec-headers.tar.gz")), work)
    nv_inc = os.path.join(nv_dir, "include")

    pc_shim = os.path.join(work, "pkg-config")
    x264_inc = os.path.join(x264_prefix, "include").replace(os.sep, "/")
    x264_lib = os.path.join(x264_prefix, "lib").replace(os.sep, "/")
    nv_inc_posix = nv_inc.replace(os.sep, "/")
    with open(pc_shim, "w", newline="\n") as f:
        f.write("#!/usr/bin/env bash\n"
                "mode=cflags\n"
                "pkg=x264\n"
                "for a in \"$@\"; do\n"
                "  case \"$a\" in\n"
                "    --libs*) mode=libs ;;\n"
                "    --modversion) mode=version ;;\n"
                "    --exists) mode=exists ;;\n"
                "    *ffnvcodec*) pkg=ffnvcodec ;;\n"
                "  esac\n"
                "done\n"
                "if [ \"$mode\" = exists ]; then exit 0; fi\n"
                "if [ \"$mode\" = version ]; then\n"
                "  if [ \"$pkg\" = ffnvcodec ]; then echo 12.1.14; else echo 0.165; fi\n"
                "  exit 0\n"
                "fi\n"
                f"if [ \"$pkg\" = ffnvcodec ]; then\n"
                f"  [ \"$mode\" = cflags ] && echo \"-I{nv_inc_posix}\"\n"
                "else\n"
                f"  if [ \"$mode\" = cflags ]; then echo \"-I{x264_inc}\"; else echo \"-L{x264_lib} -lx264\"; fi\n"
                "fi\nexit 0\n")
    os.chmod(pc_shim, 0o755)

    ff_src = os.path.join(work, "ffmpeg-7.1.1")
    if not os.path.isdir(ff_src):
        extract_archive(download(FFMPEG_URL, os.path.join(work, "ffmpeg-7.1.1.tar.xz")), work)

    bdir = ff_src
    pc_posix = msys_path_of(pc_shim)
    cmd = [
        bash, "./configure",
        "--arch=x86_64", "--target-os=mingw32", "--enable-cross-compile",
        "--cross-prefix=x86_64-w64-mingw32-",
        f"--pkg-config={pc_posix}",
        f"--extra-cflags=-I{nv_inc_posix}",
        f"--extra-ldflags=-L{x264_lib} -static",
        "--disable-everything", "--disable-programs", "--enable-ffmpeg", "--disable-doc", "--enable-gpl",
        "--disable-autodetect", "--disable-hwaccels", "--disable-postproc", "--disable-iconv", "--disable-zlib",
        "--disable-network", "--disable-avdevice", "--disable-debug", "--disable-stripping",
        "--disable-ffplay", "--disable-ffprobe",
        "--enable-protocol=file", "--enable-protocol=pipe", "--enable-protocol=fd",
        "--enable-demuxer=rawvideo", "--enable-decoder=rawvideo",
        "--enable-encoder=libx264", "--enable-libx264",
        "--enable-encoder=h264_mf", "--enable-encoder=mpeg4", "--enable-mediafoundation",
        "--enable-nvenc", "--enable-ffnvcodec", "--enable-encoder=h264_nvenc",
        "--enable-parser=h264", "--enable-parser=hevc", "--enable-bsf=h264_mp4toannexb,null",
        "--enable-muxer=mp4",
        "--enable-filter=scale,format,buffer,buffersink,null,aresample,anull",
    ]
    print("[build] ffmpeg configure ...", flush=True)
    subprocess.check_call(cmd, cwd=bdir, env=env)
    print("[build] ffmpeg make ...", flush=True)
    subprocess.check_call([make_exe, f"-j{args.jobs}", f"SHELL={sh_win}"], cwd=bdir, env=env)
    os.makedirs(os.path.dirname(output), exist_ok=True)
    subprocess.check_call([os.path.join(ucrt_bin, "strip.exe"), "--strip-all",
                           os.path.join(bdir, "ffmpeg.exe"), "-o", output],
                          cwd=bdir, env=env)
    check_env = {"PATH": r"C:\Windows\System32", "SystemRoot": os.environ.get("SystemRoot", r"C:\Windows")}
    chk = subprocess.run([output, "-hide_banner", "-version"], env=check_env,
                         capture_output=True, text=True, timeout=15)
    if chk.returncode != 0:
        raise RuntimeError(f"精简 ffmpeg 在干净系统 PATH 下运行失败（可能带了非系统 DLL 依赖）：{chk.stderr}")
    mb = os.path.getsize(output) / 1024 / 1024
    print(f"[done] {output} ({mb:.2f} MB, 干净环境自检通过)", flush=True)


if __name__ == "__main__":
    main()
