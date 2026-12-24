/**
 * The operating system's notifications: the person's switch, and the shell's commands
 * (src-tauri/src/notify.rs). Desktop only: the web UI has neither.
 *
 * The switch is this machine's (localStorage), on unless turned off. The system asks for its
 * permission by itself when the first notification is shown, so nothing is asked at launch.
 *
 * @exports NotificationPermission, notificationsSupported, notificationsOn, setNotificationsOn,
 *   readNotificationPermission, windowFocused, notifyPerson
 */
import { invoke } from '@tauri-apps/api/core';
import { getCurrentWindow } from '@tauri-apps/api/window';
import { isDesktop } from './tauri';

/** `prompt`: the system has not asked yet. `unknown`: this system does not say. */
export type NotificationPermission = 'granted' | 'denied' | 'prompt' | 'unknown';

const STORAGE_KEY = 'swarmai-system-notifications';

export const notificationsSupported = (): boolean => isDesktop();

export const notificationsOn = (): boolean => localStorage.getItem(STORAGE_KEY) !== 'off';

export function setNotificationsOn(on: boolean): void {
  localStorage.setItem(STORAGE_KEY, on ? 'on' : 'off');
}

export async function readNotificationPermission(): Promise<NotificationPermission> {
  try {
    return await invoke<NotificationPermission>('notification_permission');
  } catch {
    return 'unknown';
  }
}

export async function windowFocused(): Promise<boolean> {
  try {
    return await getCurrentWindow().isFocused();
  } catch {
    return document.hasFocus();
  }
}

/** Show one, unless the system refuses SwarmAI's: Settings says so, nothing else does. */
export async function notifyPerson(title: string, body: string): Promise<void> {
  if (await readNotificationPermission() === 'denied') return;
  try {
    await invoke('notification_show', { title, body });
  } catch (e) {
    console.warn('[Notifications] not shown:', e);
  }
}
