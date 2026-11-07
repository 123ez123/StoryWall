export type KeyAction = "ignore" | "record-down" | "record-up" | "advance" | "newline" | "block-advance" | "cancel";

export type KeyContext = {
  composing: boolean;
  repeat: boolean;
  recording: boolean;
  inField: boolean;
  captureMode: boolean;
  hotkey: "Alt" | "F8" | "Space";
  key: string;
  code: string;
  altKey: boolean;
  ctrlKey: boolean;
  metaKey: boolean;
  shiftKey: boolean;
  type: "keydown" | "keyup";
};

const BLOCKED = new Set(["KeyW", "KeyT", "KeyR", "KeyL", "KeyN", "KeyP", "KeyW"]);

export function isBlockedHotkey(code: string, ctrl: boolean, meta: boolean) {
  return (ctrl || meta) && BLOCKED.has(code);
}

export function decideKey(event: KeyContext): KeyAction {
  if (event.composing || event.key === "Process") return "ignore";
  if (event.repeat) return "ignore";
  const hotkeyDown = matchHotkey(event) && event.type === "keydown";
  const hotkeyUp = matchHotkey(event) && event.type === "keyup";
  if (event.recording) {
    if (event.key === "Escape" && event.type === "keydown") return "cancel";
    if (event.type === "keydown" && (event.key === "Enter" || ((event.ctrlKey || event.metaKey) && event.key === "Enter"))) return "block-advance";
    if (hotkeyUp) return "record-up";
    return "ignore";
  }
  if (hotkeyDown && event.captureMode && !(event.hotkey === "Space" && event.inField)) return "record-down";
  if (hotkeyUp) return "ignore";
  const commandEnter = event.key === "Enter" && (event.ctrlKey || event.metaKey);
  if (event.inField) {
    if (commandEnter && event.type === "keydown") return "advance";
    if (event.key === "Enter" && event.type === "keydown") return "newline";
    return "ignore";
  }
  if (event.captureMode && event.type === "keydown" && (event.key === "Enter" || commandEnter)) return "advance";
  return "ignore";
}

function matchHotkey(event: KeyContext) {
  if (event.ctrlKey || event.metaKey) return false;
  if (event.hotkey === "Alt") return event.key === "Alt" || event.code === "AltLeft" || event.code === "AltRight";
  if (event.hotkey === "F8") return event.key === "F8";
  if (event.hotkey === "Space") return event.code === "Space" || event.key === " ";
  return false;
}

export function defaultHotkey() {
  const platform = navigator.platform || "";
  const mac = /Mac|iPhone|iPad/.test(platform) || /Mac OS/.test(navigator.userAgent);
  const stored = localStorage.getItem(mac ? "storywall.hotkey.mac" : "storywall.hotkey.win");
  if (stored === "Alt" || stored === "F8" || stored === "Space") return stored;
  return mac ? "Alt" : "F8";
}

export const HOTKEY_CONFLICTS = [
  "Mac 上 Ctrl+Space、Cmd+Space 常被输入法或 Spotlight 占用，不建议用作录音键。",
  "Mac 的功能键可能被当成媒体键，F8 往往要配合 fn。这需要在真实 Mac 上验证。",
  "Windows 上单独按 Alt 可能把焦点送到浏览器菜单。这需要在真实 Windows 上验证。",
  "Ctrl/Cmd 加 W、T、R、L、N、P 是浏览器快捷键，不能设为录音键。",
  "网页无法知道操作系统和输入法占用了哪些键，所以这里只给出已知冲突，不承诺检测全部冲突。",
];
