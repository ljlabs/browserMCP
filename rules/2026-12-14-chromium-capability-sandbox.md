# Chromium sandbox capabilities

**Symptom:** Chromium started under Docker but exited its zygote when all capabilities were dropped, so later MCP calls could not reconnect to CDP.

**Failed approaches:** Keeping `no-new-privileges` blocked Chromium's setuid sandbox helper. Disabling that helper did not work because this host did not provide a usable unprivileged user-namespace path.

**Fix:** Drop all capabilities, then add only `SETUID`, `SETGID`, and `SYS_CHROOT` for Chromium's setuid sandbox. Keep the seccomp profile and verify several consecutive MCP calls, not just startup.

**Signal:** A successful initial navigation followed by CDP connection refusal usually means Chromium's zygote exited; inspect container process state and startup logs before debugging the MCP request handler.
