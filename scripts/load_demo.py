"""生成 / 安装演示假数据。

默认只写到 demo/演示数据/（含 data.json + 代肝截图/），不会动你的真实数据：
    python scripts/load_demo.py

直接装到程序数据（先自动备份，等价于设置页的「载入演示数据…」，建议先退出程序）：
    python scripts/load_demo.py --apply
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def main():
    ap = argparse.ArgumentParser(description="生成 / 安装代肝工具箱演示数据")
    ap.add_argument("--apply", action="store_true", help="装到程序真实数据文件（先自动备份）")
    ap.add_argument("--append-local", action="store_true",
                    help="在当前程序数据里追加一组带 [演示] 前缀的测试数据（不替换原数据，先备份）")
    ap.add_argument("--remove-local", action="store_true", help="移除之前用 --append-local 追加的测试数据")
    ap.add_argument("--data-file", default="", help="自定义 data.json 路径")
    ap.add_argument("--root", default="", help="演示截图 / 录像保存文件夹")
    args = ap.parse_args()

    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841 — 画假截图 / 假录像要字体

    from app import constants, demo
    if args.append_local:
        data_file = os.path.abspath(args.data_file or constants.DATA_FILE)
        info = demo.append_local_demo(data_file)
        print(f"已向现有数据追加测试数据：{info['data_file']}")
        print(f"测试客户 {info['customers']} 个 / 测试任务 {info['tasks']} 个 / 测试计划项 {info['items']} 个")
        print(f"测试文件文件夹：{info['root_dir']}")
        print(f"原数据备份：{info['backup'] or '（原来没有数据文件）'}")
        print("请先退出正在运行的代肝工具箱再执行本命令，执行完重新打开即可看到 [演示] 数据；"
              "也可以在设置页点「移除追加的测试数据」。")
        return
    if args.remove_local:
        data_file = os.path.abspath(args.data_file or constants.DATA_FILE)
        info = demo.remove_local_demo(data_file)
        print("已移除追加的测试数据" if info.get("removed") else "没有找到追加的测试数据")
        print(f"移除客户 {info.get('customers', 0)} 个 / 任务 {info.get('tasks', 0)} 个 / 计划项 {info.get('items', 0)} 个")
        return
    if args.apply:
        data_file = os.path.abspath(args.data_file or constants.DATA_FILE)
        info = demo.install_demo(data_file, args.root or None)
        print(f"已安装演示数据：{info['data_file']}")
        print(f"演示截图 / 录像：{info['root_dir']}")
        print(f"原数据备份：{info['backup'] or '（原来没有数据文件）'}")
        print("如果代肝工具箱正在运行，请退出后重新打开；也可以在「设置 → 数据」里点「恢复演示前的数据」。")
        return

    out_file = os.path.abspath(args.data_file or os.path.join(ROOT, "demo", "演示数据", "data.json"))
    root = os.path.abspath(args.root or os.path.join(os.path.dirname(out_file), "代肝截图"))
    data = demo.build_demo(root)
    os.makedirs(os.path.dirname(out_file), exist_ok=True)
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print(f"已生成演示数据：{out_file}")
    print(f"假截图 / 假录像：{root}")
    print("要真正载入程序，请点「设置 → 数据 → 载入演示数据…」，或运行：python scripts/load_demo.py --apply")


if __name__ == "__main__":
    main()
