# apps/desktop — Tauri 2 shell (placeholder)

Intentionally empty until **Phase 12** (`docs/IMPLEMENTATION_ROADMAP.md`). No Rust code or Tauri config is
committed before then, so nothing here is built, tested or shipped yet.

Decisions already fixed for Phase 12 (see `docs/TECHNICAL_DECISIONS.md`):
- Backend packaged with PyInstaller (onedir) and launched as a Tauri sidecar (`bundle.externalBin`,
  `-x86_64-pc-windows-msvc` suffix).
- WebView2 shipped with `webviewInstallMode: offlineInstaller` (or `fixedRuntime`) — no internet at install.
- Sidecar lifetime bound to the app with a Windows Job Object; backend bound to 127.0.0.1 with a per-launch token.
