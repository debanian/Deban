// What is said when a meeting heard nothing, and the way to the Mac permission.
export const CAPTURE_STRINGS = {
  en: {
    noSpeechEnded: 'The last meeting ended without recording any speech. Check system permissions and audio devices.',
    screenPermission: 'Screen & System Audio Recording',
    screenPermissionHint: 'Deban needs this to hear meeting audio. Deban may reopen after you change it.',
    openSystemSettings: 'Open System Settings',
  },
  ja: {
    noSpeechEnded: '前の会議は、発言が一つも記録されないまま終了しました。システム権限と音声デバイスを確認してください。',
    screenPermission: '画面収録とシステムオーディオ録音',
    screenPermissionHint: '会議の音声を聞き取るために必要です。変更すると Deban が開き直すことがあります。',
    openSystemSettings: 'システム設定を開く',
  },
  zh: {
    noSpeechEnded: '上一场会议没有记录到任何发言就结束了。请检查系统权限和音频设备。',
    screenPermission: '录屏与系统录音权限',
    screenPermissionHint: 'Deban 需要这项权限才能听到会议声音。修改后 Deban 可能会重新打开。',
    openSystemSettings: '打开系统设置',
  },
  'zh-Hant': {
    noSpeechEnded: '上一場會議沒有記錄到任何發言就結束了。請檢查系統權限和音訊裝置。',
    screenPermission: '螢幕與系統錄音權限',
    screenPermissionHint: 'Deban 需要這項權限才能聽到會議聲音。修改後 Deban 可能會重新開啟。',
    openSystemSettings: '打開系統設定',
  },
}
