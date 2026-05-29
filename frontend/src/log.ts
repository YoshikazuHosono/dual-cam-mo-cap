// フロントのロギング。コンソールに出しつつ、サーバーの /log へ送って
// server/data/logs/dualcam.log に集約する（コケた時に後から調査できるように）。

type Level = "info" | "warn" | "error";

async function postLog(level: Level, message: string, context?: Record<string, unknown>): Promise<void> {
  try {
    await fetch("/log", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ level, message, context: context ?? null }),
    });
  } catch {
    // ログ送信の失敗で本処理を巻き込まない
  }
}

export function logInfo(message: string, context?: Record<string, unknown>): void {
  console.log("[dualcam]", message, context ?? "");
  void postLog("info", message, context);
}

export function logWarn(message: string, context?: Record<string, unknown>): void {
  console.warn("[dualcam]", message, context ?? "");
  void postLog("warn", message, context);
}

export function logError(message: string, context?: Record<string, unknown>): void {
  console.error("[dualcam]", message, context ?? "");
  void postLog("error", message, context);
}

/**
 * 未捕捉のエラー/Promise rejection を拾ってログ送信する。
 * onMessage を渡すと、画面にも短く出せる（無言で固まるのを防ぐ）。
 */
export function installGlobalHandlers(onMessage?: (msg: string) => void): void {
  window.addEventListener("error", (e) => {
    const msg = `未捕捉エラー: ${e.message} @ ${e.filename}:${e.lineno}`;
    logError(msg, { stack: e.error?.stack });
    onMessage?.(msg);
  });
  window.addEventListener("unhandledrejection", (e) => {
    const reason = e.reason as { message?: string; stack?: string } | undefined;
    const msg = `未処理のPromise拒否: ${reason?.message ?? String(e.reason)}`;
    logError(msg, { stack: reason?.stack });
    onMessage?.(msg);
  });
}
