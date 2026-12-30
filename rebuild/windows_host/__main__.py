import sys

from host import parse, run

if __name__ == "__main__":
    try:
        raise SystemExit(run(parse()))
    except (ValueError, RuntimeError, OSError) as exc:
        detail = str(exc)
        if any(
            key in detail
            for key in ("already open in another gateway", "emulator gateway is running", "Save in use")
        ):
            print("存档正被占用或无法独占打开。请先关闭另一个游戏窗口或数据库编辑器。", file=sys.stderr)
        elif "Cannot identify" in detail:
            print("无法确认原模拟器使用的角色，已停止启动。请检查网关日志和存档绑定。", file=sys.stderr)
        elif "Save schema" in detail or "expected an existing" in detail:
            print("找不到兼容的现有存档。启动器不会自动建库或迁移。", file=sys.stderr)
        print(detail, file=sys.stderr)
        raise SystemExit(1) from None
