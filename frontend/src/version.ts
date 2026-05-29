// アプリのバージョン定数（単一の真実の源 = package.json）。
// 実体は vite.config.ts が package.json の version を define で __APP_VERSION__ に注入する。
// 出力FBXのファイル名などで参照する。

declare const __APP_VERSION__: string;

export const APP_VERSION: string = __APP_VERSION__;
