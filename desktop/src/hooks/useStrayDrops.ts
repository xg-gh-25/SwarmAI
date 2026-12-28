/**
 * useStrayDrops — a file of the computer dragged over the app where nothing takes it: the
 * pointer says so, and the drop does nothing (a browser would leave the app for the file).
 *
 * While one is dragged, framed pages take no pointer (`data-file-drag` on the root, index.css):
 * the drag would be the frame's own, the app would hear no more of it, and a page Swarm wrote
 * would be handed the file.
 *
 * Mounted once, at the root of the app. Listens on the window after everything inside: what
 * takes files has called `preventDefault` by then.
 *
 * @exports useStrayDrops, hasFiles
 */
import { useEffect } from 'react';

export const hasFiles = (data: DataTransfer | null) => Array.from(data?.types ?? []).includes('Files');

export function useStrayDrops(): void {
  useEffect(() => {
    const root = document.documentElement;
    const enter = (e: DragEvent) => { if (hasFiles(e.dataTransfer)) root.setAttribute('data-file-drag', ''); };
    const done = () => root.removeAttribute('data-file-drag');
    // left the window: a drag that ends outside sends no other event
    const leave = (e: DragEvent) => { if (!e.relatedTarget) done(); };
    const refuse = (e: DragEvent) => {
      if (!hasFiles(e.dataTransfer) || e.defaultPrevented) return;
      e.preventDefault();
      e.dataTransfer!.dropEffect = 'none';
    };
    window.addEventListener('dragenter', enter, true);
    window.addEventListener('dragleave', leave, true);
    window.addEventListener('drop', done, true);
    window.addEventListener('dragend', done, true);
    window.addEventListener('dragover', refuse);
    window.addEventListener('drop', refuse);
    return () => {
      done();
      window.removeEventListener('dragenter', enter, true);
      window.removeEventListener('dragleave', leave, true);
      window.removeEventListener('drop', done, true);
      window.removeEventListener('dragend', done, true);
      window.removeEventListener('dragover', refuse);
      window.removeEventListener('drop', refuse);
    };
  }, []);
}
