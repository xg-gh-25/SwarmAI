/**
 * appZoom — puts the page of a test at an app zoom, as hooks/useZoom does in the app.
 *
 * jsdom lays nothing out: a rect a test makes up is in client px (as Chromium and WebKit 26.5
 * give it), so what a component writes to a style is that divided by the zoom.
 *
 * @exports atAppZoom
 */
export function atAppZoom(zoom: number): () => void {
  Object.defineProperty(document.documentElement, 'currentCSSZoom', { value: zoom, configurable: true });
  return () => { Reflect.deleteProperty(document.documentElement, 'currentCSSZoom'); };
}
