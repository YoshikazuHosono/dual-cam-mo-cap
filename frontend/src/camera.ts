// 2台のカメラの列挙・バインド。getUserMedia({deviceId}) で各<video>に割り当てる。

export interface CameraDevice {
  deviceId: string;
  label: string;
}

/** カメラ一覧を取得する。ラベル取得には先に一度 getUserMedia の許可が要る。 */
export async function listCameras(): Promise<CameraDevice[]> {
  // 許可を取らないと label が空になるので、一度だけ取得して即停止する
  try {
    const tmp = await navigator.mediaDevices.getUserMedia({ video: true });
    tmp.getTracks().forEach((t) => t.stop());
  } catch {
    // 許可拒否でも列挙は試みる（ラベルは空かもしれない）
  }
  const devices = await navigator.mediaDevices.enumerateDevices();
  return devices
    .filter((d) => d.kind === "videoinput")
    .map((d, i) => ({ deviceId: d.deviceId, label: d.label || `カメラ ${i + 1}` }));
}

/** 指定 deviceId のストリームを<video>にバインドして再生する。返り値は停止用のstream。 */
export async function bindCamera(
  video: HTMLVideoElement,
  deviceId: string,
): Promise<MediaStream> {
  // 既存ストリームがあれば止める
  const prev = video.srcObject as MediaStream | null;
  if (prev) prev.getTracks().forEach((t) => t.stop());

  const stream = await navigator.mediaDevices.getUserMedia({
    video: {
      deviceId: { exact: deviceId },
      width: { ideal: 1280 },
      height: { ideal: 720 },
    },
    audio: false,
  });
  video.srcObject = stream;
  await video.play();
  return stream;
}

/** <select> をカメラ一覧で埋める。selectedIndex で初期選択を変える。 */
export function populateCameraSelect(
  select: HTMLSelectElement,
  cameras: CameraDevice[],
  selectedIndex: number,
): void {
  select.innerHTML = "";
  cameras.forEach((cam, i) => {
    const opt = document.createElement("option");
    opt.value = cam.deviceId;
    opt.textContent = cam.label;
    if (i === selectedIndex) opt.selected = true;
    select.appendChild(opt);
  });
}
