# Megapolis 4.07 仓库协作规则

在 Windows 上从仓库根目录使用 PowerShell 7。先查 `git status --short` 和相关文件的差异，保留已有修改、未跟踪的参考资料和实验记录。按任务查[根目录导航](README.md)，不必通读全部审计。

## 先隔离输入和存档

- `rebuild/local_service/data/` 下的 `megapolis-live-verify.db` 是玩家存档。测试只用独立临时库或一致的隔离副本，禁止在真档上做回放、迁移实验、重置或改值。抓取的日志、截图和临时库留在该目录的 `scratch-*` 子目录。
- [启动脚本](scripts/README.md)默认连玩家库。网关端口已占用时会复用现有服务，启动器也会复用第一台在线设备。验收前核对网关实际 DB、端口映射和隔离 AVD 的序列号，单传 `-DbPath` 或 `-AvdName` 无法保证隔离。结束只回收本次启动的进程。
- 原始 APK、`libaCity.so` 和 `cdn_rev83782_snapshot/` 保持只读。`live-rev83782-sidechannel` 是后期来源，`.108` 是设备预置后缀，不能据此声称拿到了 2018 年冻结快照。
- 派生 APK 可使用局部原生补丁。按[补丁登记簿](rebuild/native_layer/patches/README.md)校验输入哈希和原始字节，记录地址、改动、隔离验证及回退。候选包与默认包分开。

## 修改与验证

- 服务保持标准库依赖。`LocalAuthority` 负责协调，SQL 与事务归 `CityRepository`，命令分发见 [handlers](rebuild/local_service/src/megapolis_local_service/handlers/)，协议约束查[组件规格](notes/COMPONENT-SPEC.md)。
- 运行 `python tools test`，或用 `python tools test -p test_object_refs.py -v` 缩小范围。报告失败和跳过项。文档变更核查相对链接、路径和命令，工具变更覆盖对应 CLI，均无需启动玩家环境。
- 新机制、视觉或坐标改动按[工程验收要求](notes/ENGINEERING-LESSONS.md)在隔离 API 28 上离线复验。区分静态推断、请求回放和实机结果。查地址用 `python tools ref 0x01767020`；移动镜头、缩放与场内点选建筑统一用 `python tools ui` 的 TA 接口（`ta-enable --relaunch`、`goto`/`focus`/`zoom`/`tap-id`），禁止靠手动拖屏找坐标，HUD 按钮查 `python tools ui presets`。操作设备前先按[工具手册](tools/README.md)核对序列号和原始截图，验收结束后用 `ta-disable` 清理临时 `settings.ini`。

## 记录去向

- 可执行待办、复现方式和验收结论统一维护在[已知问题](notes/KNOWN-BUGS.md)，保留问题编号。专题审计保留输入版本、实测数据和证据路径，问题清单链接过去。
- 命令只在所属 README 维护，入口变动同步检查根目录导航。避免另建按日期或会话滚动的交接文件，也不在 README 维护测试总数、源码行数或完成率。
