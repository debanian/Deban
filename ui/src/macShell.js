// The Mac shell's own bridge. Browsers and the Windows shell do not have it.
export const macBridge = () => globalThis.window?.webkit?.messageHandlers?.debanPermissions

export async function openScreenRecordingSettings(bridge = macBridge()) {
  // Asking first puts Deban in that list even if permission was never requested.
  await bridge.postMessage('screen').catch(() => {})
  await bridge.postMessage('screenSettings')
}
