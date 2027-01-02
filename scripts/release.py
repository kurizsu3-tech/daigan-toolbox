"""一键发布：跑测试 → 按 spec 打包 exe → 校验模块打进包 → 打 zip 到 release/ → 生成 sha256。

用法：
    python scripts/release.py                      # 精简包（不带内置录屏组件）：测试 → 打包 → zip + sha256
    python scripts/release.py --with-recorder      # 带内置录屏包：自动准备精简 ffmpeg，并打进 release
    python scripts/release.py --skip-tests         # 跳过测试直接打包
    python scripts/release.py --zip-only           # 只把现有 dist/ 打成 zip + sha256（不重跑测试和打包）
    python scripts/release.py --distpath X         # 指定打包输出目录（默认 <项目>/dist），方便在不中断运行中 exe 时验证构建
"""
import argparse
import hashlib
import os
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app.constants import APP_VERSION  # noqa: E402

REQUIRED_MODULES = ("ui.region_select", "app.media_control", "ui.welcome")


class RunningExeError(RuntimeError):
    pass


def run(cmd, env=None):
    print(f"$ {' '.join(cmd)}", flush=True)
    subprocess.check_call(cmd, cwd=ROOT, env=env)


def running_dist_exes(dist_root):
    """返回正在运行且可执行文件位于 dist_root 下的进程 [(pid, path)]（Windows CIM 查询）。"""
    dist_root = os.path.normcase(os.path.abspath(dist_root))
    ps = ("Get-CimInstance Win32_Process -Filter \"Name='DaiganToolbox.exe'\" | "
          "ForEach-Object { \"$($_.ProcessId)`t$($_.ExecutablePath)\" }")
    try:
        out = subprocess.check_output(["powershell.exe", "-NoProfile", "-Command", ps],
                                      text=True, timeout=15, stderr=subprocess.DEVNULL)
    except Exception:
        return []
    found = []
    for line in out.splitlines():
        if "\t" not in line:
            continue
        pid, path = line.split("\t", 1)
        if path.strip() and os.path.normcase(os.path.abspath(path.strip())).startswith(dist_root + os.sep):
            found.append((pid.strip(), path.strip()))
    return found


def run_tests():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], env=env)


def ensure_bundled_ffmpeg():
    ff = os.path.join(ROOT, "vendor", "ffmpeg", "ffmpeg.exe")
    if os.path.isfile(ff):
        return ff
    run([sys.executable, os.path.join(ROOT, "scripts", "build_minimal_ffmpeg.py")])
    if not os.path.isfile(ff):
        raise RuntimeError(f"内置录屏编码器构建失败：{ff}")
    return ff


def build_exe(dist_root, with_recorder=False):
    procs = running_dist_exes(dist_root)
    if procs:
        pids = "、".join(pid for pid, _ in procs)
        raise RunningExeError(
            f"检测到正在运行的工具箱进程（PID {pids}）来自 {dist_root}。\n"
            "为避免文件被占用导致打包失败，请先在系统托盘右键「退出」工具箱后重跑本脚本；\n"
            f"或临时用 --distpath <其它目录> 打包并输出 zip（现有 release zip 不受影响）。")
    if with_recorder:
        ensure_bundled_ffmpeg()
    env = dict(os.environ, DAIGAN_WITH_RECORDER="1" if with_recorder else "0")
    run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
         "--distpath", dist_root, "DaiganToolbox.spec"], env=env)
    toc_path = os.path.join(ROOT, "build", "DaiganToolbox", "PYZ-00.toc")
    with open(toc_path, "r", encoding="utf-8", errors="replace") as f:
        toc = f.read()
    required = list(REQUIRED_MODULES)
    if with_recorder:
        required += ["app.recorder", "mss", "mss.windows.gdi"]
    missing = [m for m in required if m not in toc]
    if missing:
        raise RuntimeError(f"打包校验失败：PYZ-00.toc 缺少模块 {missing}")

    app_dir = os.path.join(dist_root, "DaiganToolbox")
    ff_in_pkg = os.path.join(app_dir, "_internal", "ffmpeg", "ffmpeg.exe")
    if with_recorder and not os.path.isfile(ff_in_pkg):
        raise RuntimeError(f"打包校验失败：带内置录屏选项的包中缺少 {ff_in_pkg}")
    if not with_recorder and os.path.isfile(ff_in_pkg):
        raise RuntimeError("精简包校验失败：不应包含内置 ffmpeg.exe")


def make_zip(dist_root, with_recorder=False):
    app_dir = os.path.join(dist_root, "DaiganToolbox")
    exe = os.path.join(app_dir, "DaiganToolbox.exe")
    if not os.path.isfile(exe):
        raise FileNotFoundError(f"找不到 {exe}，请先打包")

    release_dir = os.path.join(ROOT, "release")
    os.makedirs(release_dir, exist_ok=True)
    suffix = "-recorder" if with_recorder else ""
    name = f"DaiganToolbox-v{APP_VERSION}-win64{suffix}.zip"
    zip_path = os.path.join(release_dir, name)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for dp, _dn, fn in os.walk(app_dir):
            for file in sorted(fn):
                full = os.path.join(dp, file)
                arc = "DaiganToolbox/" + os.path.relpath(full, app_dir).replace(os.sep, "/")
                zf.write(full, arc)

    sha = hashlib.sha256()
    with open(zip_path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            sha.update(chunk)
    sha_path = zip_path + ".sha256"
    with open(sha_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(f"{sha.hexdigest()}  {name}\n")
    print(f"ZIP: {zip_path} ({os.path.getsize(zip_path) / 1024 / 1024:.1f} MB)")
    print(f"SHA256: {sha_path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-tests", action="store_true")
    ap.add_argument("--zip-only", action="store_true")
    ap.add_argument("--with-recorder", action="store_true",
                    help="打包时内置精简录屏组件（vendor/ffmpeg/ffmpeg.exe + mss）；默认不带以减小体积")
    ap.add_argument("--no-zip", action="store_true", help="只打包到 dist（含运行进程占用检查），不生成 release zip")
    ap.add_argument("--distpath", default=os.path.join(ROOT, "dist"), help="打包输出目录，默认项目下的 dist")
    args = ap.parse_args()
    dist_root = os.path.abspath(args.distpath)
    try:
        if not args.zip_only:
            if not args.skip_tests:
                run_tests()
            build_exe(dist_root, with_recorder=args.with_recorder)
        if not args.no_zip:
            make_zip(dist_root, with_recorder=args.with_recorder)
    except RunningExeError as e:
        print(f"无法打包：{e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
