# 资源恢复路线历史归档（2026-10-06 → 2026-12-12）

> **一句话总结**：2026-10-06 验证的三条旧路线——APKPure 18.0.0 Play PairIP 门禁（路线 A）、俄区旧域名 `bs-city-mobile-ru` 实测 NXDOMAIN（路线 B）与无真实数据时的最小合成探针（路线 C）——均已完成历史定位使命并归档；当前主线已由 2026-12-12 发现的国际服免登录公开 CDN（`https://cdn-city-int-2.socialquantum.com`，`live-rev83782-sidechannel`）+ 4.07 零 native 绕过实机进城方案全面接管。

- **当前主线实证与冷备/实机记录**：见 [`WEB-ASSET-RECOVERY-AUDIT.md`](WEB-ASSET-RECOVERY-AUDIT.md)
- **保留备用的非 Play 现役协议参考入口**（仅在需要对照官方协议报文时使用）：Windows Store（`9nblggh3lv5k`）与华为 AppGallery（`C108094203`），可绕过早期路线 A 遇到的 Google PairIP 授权层。
- **保留备查的本地归档索引**（位于 `.gitignore` 目录）：`rebuild/local_service/data/route-b-apk-inventory.json`、`Megapolis_18.0.0_63911_*.xapk`。
