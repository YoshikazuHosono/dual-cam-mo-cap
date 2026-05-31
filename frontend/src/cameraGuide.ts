// カメラ設置ガイド画面。撮影前の配置決めを助ける静的な案内。
// 図は server/scripts/make_camera_layout.py が生成した /camera_layout.svg を参照（視覚ソースは単一）。
// 詳しい解説は docs/CAMERA_PLACEMENT.md。

export interface CameraGuideCallbacks {
  onExit: () => void;
}

export class CameraGuide {
  private root: HTMLElement;

  constructor(container: HTMLElement, private cb: CameraGuideCallbacks) {
    this.root = container;
    this.build();
  }

  private build(): void {
    this.root.innerHTML = `
      <div class="camera-guide">
        <h2>カメラ設置ガイド</h2>
        <p class="hint">この通りに置くと前傾・斜めや関節の飛びが大きく減ります。2台はしっかり固定し、キャリブ後は動かさないでください。</p>
        <img class="guide-figure" src="/camera_layout.svg" alt="カメラ推奨設置位置（上面図・側面図）" />
        <ul>
          <li><b>距離</b>：被写体まで <b>約2.5〜3m</b>（全身が余白付きで収まる）</li>
          <li><b>間隔</b>：カメラ2台を <b>約1m</b> 離す</li>
          <li><b>開き</b>：被写体から見て <b>左右±25〜30°（視差50〜60°）</b> が三角測量に最適</li>
          <li><b>高さ</b>：<b>胸〜腰</b>（約1.0〜1.2m）</li>
          <li class="warn-line">レンズは<b>水平</b>に。下向き（俯角）は<b>直立が前傾して出力される原因</b>です（自動補正は既定ONですが、まず物理的に水平が一番）。</li>
          <li>背を向ける動き・360°回転は<b>2眼が苦手</b>（背面は死角）。回したいときはカメラをやや広めに、重要なポーズは正面寄りで。</li>
        </ul>
      </div>
      <div class="btn-row">
        <button class="btn-back guide-back">撮影に戻る</button>
      </div>
    `;
    this.root.querySelector<HTMLButtonElement>(".guide-back")!.addEventListener("click", () =>
      this.cb.onExit(),
    );
  }
}
