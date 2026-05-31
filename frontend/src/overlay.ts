// オーバーレイ canvas を動画に正しく重ねるための共有ユーティリティ。
//
// 罠: <video> と <canvas> は同じ箱に object-fit: cover で重ねている。canvas の内部解像度
// （backing store）が動画の実解像度と縦横比が違うと、cover のトリミング量が両者でズレ、
// 正規化座標(0..1)で打った点が画面端ほどズレて見える。canvas を動画と同じ実寸に揃えれば
// cover が両者にまったく同じ拡縮・トリミングをかけるので、x*w, y*h がそのまま一致する。

/**
 * overlay の内部解像度を video の実解像度（videoWidth/Height）に同期する。
 * 動画メタデータ未確定（実寸0）のときは触らず false を返す（呼び出し側はそのまま描けばよい）。
 * 既に一致していれば何もしない（描画毎に呼んでも安い）。
 */
export function syncOverlaySize(overlay: HTMLCanvasElement, video: HTMLVideoElement): boolean {
  const vw = video.videoWidth;
  const vh = video.videoHeight;
  if (vw === 0 || vh === 0) return false; // まだストリーム未確定
  if (overlay.width !== vw || overlay.height !== vh) {
    overlay.width = vw;
    overlay.height = vh;
  }
  return true;
}
